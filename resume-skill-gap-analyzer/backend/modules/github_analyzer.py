"""
=============================================================================
 GitHub Profile Analyzer Module
=============================================================================
 Role in the pipeline:
   This is the SECOND stage. It connects to the GitHub REST API v3 to fetch
   a user's public repositories, analyzes the programming languages used,
   and maps them to skills from the master skills list.

 This provides "demonstrated" skills — things the candidate has actually
 coded, as opposed to "claimed" skills from the resume.

 API Reference: https://docs.github.com/en/rest
=============================================================================
"""

import asyncio
import base64
import json
import math
import os
import re
import time
from typing import Dict, List, Optional, Tuple
from urllib.parse import quote

import httpx
from loguru import logger

from modules.resume_parser import find_skills
from modules.code_quality_analyzer import (
    is_code_file, should_skip_path, detect_language, analyze_code_quality,
)

# Semaphore to limit concurrent GitHub API requests
_github_semaphore = asyncio.Semaphore(10)

# Ask GitHub for a full language breakdown of this many repos (most recent first).
# Older ones still count through the main language GitHub lists for them.
MAX_LANGUAGE_REPOS = 30

# Source files per profile to send to the AI for review. Off by default: each file
# costs about 4,000 tokens, and Groq's free tier allows about 8,000 a minute.
CODE_REVIEW_FILES = int(os.getenv("GITHUB_CODE_REVIEW_FILES", "0") or 0)


class GitHubAnalyzer:
    """Analyzes a GitHub user's public profile to extract demonstrated skills."""

    # Base URL for the GitHub REST API v3
    API_BASE = "https://api.github.com"

    def __init__(self, github_token: Optional[str] = None) -> None:
        """
        Initialize the analyzer with optional authentication.

        Args:
            github_token: A GitHub personal access token for higher rate limits.
                          Without token: 60 requests/hour.
                          With token:  5,000 requests/hour.
        """
        self.headers: Dict[str, str] = {
            "Accept": "application/vnd.github.v3+json",
        }

        # Add authorization header if a token is provided
        if github_token:
            self.headers["Authorization"] = f"token {github_token}"
            logger.info("[GitHubAnalyzer] Initialized with authentication token.")
        else:
            logger.info("[GitHubAnalyzer] Initialized WITHOUT token (rate-limited to 60 req/hr).")

        # Shared async HTTP client with connection pooling
        self._client: Optional[httpx.AsyncClient] = None
        self._last_rate_limited = 0.0

    async def _get_client(self) -> httpx.AsyncClient:
        """Get or create the shared async HTTP client."""
        if self._client is None or self._client.is_closed:
            self._client = httpx.AsyncClient(
                headers=self.headers,
                timeout=httpx.Timeout(15.0, connect=10.0),
                limits=httpx.Limits(max_connections=20, max_keepalive_connections=10),
            )
        return self._client

    async def _get(self, url: str, **kwargs) -> Optional[httpx.Response]:
        """GET with the shared concurrency limit. Returns None unless it succeeds."""
        try:
            async with _github_semaphore:
                client = await self._get_client()
                response = await client.get(url, **kwargs)
        except httpx.HTTPError:
            return None
        if response.status_code in (403, 429):
            self._last_rate_limited = time.monotonic()
        return response if response.status_code == 200 else None

    async def close(self):
        """Close the async HTTP client."""
        if self._client and not self._client.is_closed:
            await self._client.aclose()

    # -----------------------------------------------------------------
    #  Fetch User Repositories
    # -----------------------------------------------------------------
    async def get_user_repos(self, username: str) -> Tuple[List[Dict], str, str]:
        """Fetch a user's public repositories. Returns (repos, status, error message)."""
        url = f"{self.API_BASE}/users/{username}/repos"
        params = {
            "per_page": 100,
            "sort": "updated",
            "type": "owner",
        }

        logger.info(f"[GitHubAnalyzer] Fetching repos for user: {username}")

        max_retries = 3
        for attempt in range(max_retries):
            try:
                client = await self._get_client()
                response = await client.get(url, params=params)

                if response.status_code == 404:
                    logger.warning(f"[GitHubAnalyzer] User '{username}' not found (404).")
                    return [], "not_found", f"GitHub user '{username}' not found."

                if response.status_code in (403, 429):
                    logger.error("[GitHubAnalyzer] Rate limit exceeded.")
                    return [], "unavailable", "GitHub API rate limit exceeded. Try again later or add a token."

                if response.status_code != 200:
                    logger.error(f"[GitHubAnalyzer] HTTP {response.status_code}")
                    return [], "unavailable", f"GitHub API error: HTTP {response.status_code}"

                repos_data = response.json()

                repos = []
                for repo in repos_data:
                    repos.append({
                        "name": repo.get("name", ""),
                        "language": repo.get("language"),
                        "description": repo.get("description", ""),
                        "stargazers_count": repo.get("stargazers_count", 0),
                        "fork": repo.get("fork", False),
                        "topics": repo.get("topics", []),
                    })

                logger.info(f"[GitHubAnalyzer] Found {len(repos)} repositories.")
                return repos, "ok", ""

            except httpx.HTTPError as e:
                wait = 2 ** attempt
                logger.warning(f"[GitHubAnalyzer] Retry {attempt+1}/{max_retries} after {e.__class__.__name__}, waiting {wait}s...")
                if attempt < max_retries - 1:
                    await asyncio.sleep(wait)
                else:
                    return [], "unavailable", f"GitHub API failed after {max_retries} retries: {e}"

    # -----------------------------------------------------------------
    #  Fetch Repository Languages (async)
    # -----------------------------------------------------------------
    async def get_repo_languages(self, username: str, repo_name: str) -> Dict[str, int]:
        """Get the byte count of each programming language in a repository."""
        response = await self._get(f"{self.API_BASE}/repos/{username}/{repo_name}/languages")
        return response.json() if response else {}

    # -----------------------------------------------------------------
    #  Full Profile Analysis (Main Entry Point) — now async
    # -----------------------------------------------------------------
    async def analyze_github_profile(
        self,
        username: str,
        skills_master: Dict[str, List[str]],
        analyze_code: bool = False,
    ) -> Dict:
        """
        Perform a full analysis of a GitHub user's public profile.
        Now uses async httpx with concurrent requests for massive speedup.
        """
        logger.info(f"[GitHubAnalyzer] Analyzing profile: {username}")

        # Step 1: Fetch all repos
        started = time.monotonic()
        repos, status, error = await self.get_user_repos(username)

        if error:
            return {
                "status": status,
                "repos_analyzed": 0,
                "demonstrated_skills": [],
                "skill_proficiency": {},
                "raw_languages": {},
                "raw_topics": [],
                "error": error,
            }

        # Step 2: Filter out forked repos
        original_repos = [r for r in repos if not r["fork"]]
        logger.info(f"[GitHubAnalyzer] Analyzing {len(original_repos)} original repos (skipped forks).")

        # Step 3: Fetch languages concurrently (topics already came with the repo list)
        repo_langs_list = await asyncio.gather(*[
            self.get_repo_languages(username, repo["name"])
            for repo in original_repos[:MAX_LANGUAGE_REPOS]
        ])

        language_bytes: Dict[str, int] = {}
        all_topics: List[str] = []

        for repo_langs in repo_langs_list:
            for lang, byte_count in repo_langs.items():
                language_bytes[lang] = language_bytes.get(lang, 0) + byte_count
        for repo in original_repos:
            all_topics.extend(repo["topics"] or [])
            if repo["language"]:
                lang = repo["language"]
                if lang not in language_bytes:
                    language_bytes[lang] = 0

        all_topics = list(set(all_topics))

        logger.debug(f"[GitHubAnalyzer] Languages found: {list(language_bytes.keys())}")
        logger.debug(f"[GitHubAnalyzer] Topics found: {all_topics}")

        # Step 4: Map languages and topics to master skills
        demonstrated_skills = set()

        all_master_skills = []
        for category, skills in skills_master.items():
            all_master_skills.extend(skills)

        # Build lookup maps once (O(n) instead of O(n*m))
        skill_lower_map = {}
        skill_clean_map = {}
        for skill in all_master_skills:
            skill_lower_map[skill.lower()] = skill
            cleaned = skill.lower().replace("-", " ").replace("_", " ")
            skill_clean_map[cleaned] = skill

        # Match GitHub languages to master skills via dict lookup
        for lang in language_bytes.keys():
            match = skill_lower_map.get(lang.lower())
            if match:
                demonstrated_skills.add(match)

        # Match GitHub topics to master skills (exact cleaned match only — no substring)
        for topic in all_topics:
            topic_clean = topic.lower().replace("-", " ").replace("_", " ")
            exact = skill_clean_map.get(topic_clean)
            if exact:
                demonstrated_skills.add(exact)
            # Also try direct lowercase match
            direct = skill_lower_map.get(topic.lower())
            if direct:
                demonstrated_skills.add(direct)

        # Step 5: Calculate proficiency scores
        skill_proficiency: Dict[str, float] = {}
        if language_bytes:
            max_bytes = max(language_bytes.values(), default=1)
            if max_bytes <= 0:
                max_bytes = 1
            lang_lower_bytes = {lang.lower(): bc for lang, bc in language_bytes.items()}
            for skill in demonstrated_skills:
                skill_bytes = lang_lower_bytes.get(skill.lower(), 0)
                if skill_bytes > 0:
                    score = math.log(skill_bytes + 1) / math.log(max_bytes + 1)
                    skill_proficiency[skill] = round(score, 3)
                else:
                    skill_proficiency[skill] = 0.3

        # Step 6: Deep repo analysis — concurrent file fetches
        logger.info("[GitHubAnalyzer] Running deep analysis on top repos...")
        dep_skills = await self._deep_analyze_repos(username, original_repos[:10], all_master_skills)
        demonstrated_skills.update(dep_skills)

        # Step 7: Get commit activity stats (concurrent with nothing, but async)
        commit_stats = await self._get_commit_activity(username)

        # Step 8: Code quality analysis (optional — analyzes actual source files)
        code_quality = {}
        if analyze_code and CODE_REVIEW_FILES > 0:
            try:
                code_quality = await self.analyze_code_quality_from_repos(
                    username, original_repos[:5], max_files=CODE_REVIEW_FILES
                )
            except Exception as e:
                logger.warning(f"[GitHubAnalyzer] Code quality analysis failed (non-critical): {e}")

        demonstrated_list = sorted(demonstrated_skills)
        logger.info(f"[GitHubAnalyzer] Demonstrated skills: {demonstrated_list}")

        return {
            "status": "ok",
            # True when GitHub started refusing requests part-way through.
            "partial": self._last_rate_limited >= started,
            "repos_analyzed": len(original_repos),
            "demonstrated_skills": demonstrated_list,
            "skill_proficiency": skill_proficiency,
            "raw_languages": language_bytes,
            "raw_topics": all_topics,
            "commit_activity": commit_stats,
            "code_quality": code_quality,
            "total_repos": len(repos),
            "original_repos": len(original_repos),
            "error": "",
        }

    # -----------------------------------------------------------------
    #  Deep Repo Analysis — Parse dependency files (async + concurrent)
    # -----------------------------------------------------------------
    DEP_FILES = {
        "requirements.txt": "_parse_requirements_txt",
        "Pipfile": "_parse_pipfile",
        "package.json": "_parse_package_json",
        "pom.xml": "_parse_pom_xml",
        "Cargo.toml": "_parse_cargo_toml",
        "go.mod": "_parse_go_mod",
        "Gemfile": "_parse_gemfile",
        "build.gradle": "_parse_gradle",
        "docker-compose.yml": "_parse_docker_compose",
        "Dockerfile": "_parse_dockerfile",
    }

    DEP_TO_SKILL = {
        # Python
        "flask": "Flask", "django": "Django", "fastapi": "FastAPI",
        "tensorflow": "TensorFlow", "torch": "PyTorch", "pytorch": "PyTorch",
        "keras": "Keras", "scikit-learn": "Scikit-learn", "sklearn": "Scikit-learn",
        "pandas": "Pandas", "numpy": "NumPy", "scipy": "Statistics",
        "matplotlib": "Matplotlib", "plotly": "Plotly", "seaborn": "Seaborn",
        "sqlalchemy": "SQLAlchemy", "psycopg2": "PostgreSQL", "pymongo": "MongoDB",
        "redis": "Redis", "celery": "Celery", "pytest": "PyTest",
        "selenium": "Selenium", "spacy": "NLP", "nltk": "NLP",
        "transformers": "Hugging Face", "opencv": "Computer Vision",
        "mlflow": "MLflow", "airflow": "Airflow", "prefect": "Prefect",
        "dagster": "Dagster", "dbt": "dbt",
        "langchain": "LangChain", "llamaindex": "LlamaIndex",
        "chromadb": "ChromaDB", "pinecone": "Pinecone", "weaviate": "Weaviate",
        "polars": "Polars", "duckdb": "DuckDB", "dask": "Dask", "ray": "Ray",
        "uvicorn": "FastAPI",
        "great_expectations": "Great Expectations",
        # JavaScript/Node
        "react": "React", "react-dom": "React", "next": "Next.js",
        "vue": "Vue", "nuxt": "Nuxt.js", "svelte": "Svelte",
        "angular": "Angular", "@angular/core": "Angular",
        "express": "Express", "nestjs": "Nest.js", "@nestjs/core": "Nest.js",
        "typescript": "TypeScript",
        "webpack": "Webpack", "vite": "Vite", "esbuild": "esbuild",
        "jest": "Jest", "mocha": "Mocha", "cypress": "Cypress", "playwright": "Playwright",
        "mongoose": "Mongoose", "sequelize": "Sequelize", "prisma": "Prisma",
        "drizzle-orm": "Drizzle", "typeorm": "TypeORM",
        "graphql": "GraphQL", "@apollo/client": "GraphQL",
        "tailwindcss": "Tailwind CSS", "redux": "Redux",
        "@mui/material": "Material UI", "@chakra-ui/react": "Chakra UI",
        "styled-components": "Styled Components", "storybook": "Storybook",
        "three": "Three.js", "d3": "D3.js", "chart.js": "Chart.js", "recharts": "Recharts",
        "react-native": "React Native", "expo": "React Native",
        "electron": "Electron", "tauri": "Tauri",
        "remix": "Remix", "astro": "Astro", "gatsby": "Gatsby",
        # Docker/DevOps
        "docker": "Docker", "kubernetes": "Kubernetes", "k8s": "Kubernetes",
        "terraform": "Terraform", "ansible": "Ansible", "pulumi": "Pulumi",
        "jenkins": "Jenkins", "nginx": "Nginx",
        "helm": "Helm", "istio": "Istio", "argocd": "ArgoCD",
        "prometheus": "Prometheus", "grafana": "Grafana",
        "datadog": "Datadog", "sentry": "Sentry",
        # Cloud
        "boto3": "AWS", "aws-sdk": "AWS", "aws-cdk": "AWS",
        "azure": "Azure", "@azure": "Azure",
        "google-cloud": "GCP", "@google-cloud": "GCP",
        "firebase": "Firebase", "supabase": "Supabase",
        # Data/Messaging
        "kafka": "Kafka", "rabbitmq": "RabbitMQ", "amqplib": "RabbitMQ",
        "elasticsearch": "Elasticsearch",
        "snowflake-connector-python": "Snowflake",
        "clickhouse-driver": "ClickHouse",
        # Go
        "gin": "Gin", "fiber": "Fiber", "echo": "Echo",
        # Rust
        "actix": "Actix", "rocket": "Rocket",
        # Mobile
        "flutter": "Flutter", "ionic": "Ionic",
        # Blockchain
        "ethers": "Solidity", "web3": "Web3", "hardhat": "Smart Contracts",
    }

    # Files whose contents are commands or service names, not a dependency list.
    # Only these entries count there: "RUN echo" is not the Echo framework.
    INFRA_FILES = {"Dockerfile", "docker-compose.yml"}
    INFRA_DEPS = {
        "nginx", "redis", "kafka", "rabbitmq", "elasticsearch", "prometheus", "grafana",
        "airflow", "jenkins", "celery", "uvicorn", "mlflow", "chromadb", "weaviate",
    }

    async def _deep_analyze_repos(
        self, username: str, repos: List[Dict], master_skills: List[str]
    ) -> set:
        """Analyze top repos for dependency files and READMEs — all fetches concurrent."""
        # List each repo's top folder first, so we only request files that exist.
        listings = await asyncio.gather(*[
            self._list_root_files(username, repo["name"]) for repo in repos
        ])

        wanted = []  # (file_type, filename, repo_name)
        for repo, names in zip(repos, listings):
            wanted += [("dep", n, repo["name"]) for n in names if n in self.DEP_FILES]
            readme = next((n for n in names if n.lower() in ("readme.md", "readme.rst", "readme")), None)
            if readme:
                wanted.append(("readme", readme, repo["name"]))

        contents = await asyncio.gather(*[
            self._get_file_content(username, repo_name, name) for _, name, repo_name in wanted
        ])

        found_skills = set()
        for (file_type, filename, _), content in zip(wanted, contents):
            if not content:
                continue
            if file_type == "dep":
                found_skills.update(self._extract_skills_from_deps(content, filename))
            else:
                found_skills.update(self._extract_skills_from_readme(content, master_skills))

        logger.info(f"[GitHubAnalyzer] Deep analysis found {len(found_skills)} additional skills")
        return found_skills

    async def _list_root_files(self, username: str, repo_name: str) -> List[str]:
        """List the file names in a repo's top folder."""
        response = await self._get(f"{self.API_BASE}/repos/{username}/{repo_name}/contents/")
        data = response.json() if response else []
        if not isinstance(data, list):
            return []
        return [item["name"] for item in data if item.get("type") == "file"]

    async def _get_file_content(self, username: str, repo_name: str, file_path: str) -> str:
        """Fetch raw file content from a GitHub repo (async)."""
        response = await self._get(
            f"{self.API_BASE}/repos/{username}/{repo_name}/contents/{quote(file_path)}"
        )
        data = response.json() if response else {}
        if isinstance(data, dict) and data.get("encoding") == "base64":
            return base64.b64decode(data["content"]).decode("utf-8", errors="ignore")
        return ""

    @staticmethod
    def _package_names(content: str, filename: str) -> Optional[set]:
        """Read exact package names where the format is easy to parse, else None."""
        if filename == "package.json":
            try:
                data = json.loads(content)
            except json.JSONDecodeError:
                return set()
            names = set()
            for section in ("dependencies", "devDependencies", "peerDependencies"):
                deps = data.get(section) if isinstance(data, dict) else None
                if isinstance(deps, dict):
                    names.update(name.lower() for name in deps)
            return names
        if filename == "requirements.txt":
            names = set()
            for line in content.splitlines():
                match = re.match(r"\s*([A-Za-z0-9][A-Za-z0-9._-]*)", line)
                if match:
                    names.add(match.group(1).lower().replace("_", "-"))
            return names
        return None

    @staticmethod
    def _uses_package(dep: str, packages: set) -> bool:
        """True for the package itself or its add-ons: opencv-python, @azure/storage-blob."""
        dep = dep.lower().replace("_", "-")
        return any(
            p == dep or p.startswith(dep + "-") or p.startswith(dep + "/")
            or p.startswith("@" + dep + "/")
            for p in packages
        )

    def _extract_skills_from_deps(self, content: str, filename: str) -> set:
        """Extract skills from dependency file content."""
        found = set()
        content_lower = content.lower()

        packages = self._package_names(content, filename)
        for dep_name, skill_name in self.DEP_TO_SKILL.items():
            if filename in self.INFRA_FILES and dep_name not in self.INFRA_DEPS:
                continue
            if packages is not None:
                used = self._uses_package(dep_name, packages)
            else:
                used = re.search(
                    r"(?<![a-z0-9_-])" + re.escape(dep_name.lower()) + r"(?![a-z0-9_])",
                    content_lower,
                )
            if used:
                found.add(skill_name)

        if filename == "Dockerfile":
            found.add("Docker")
            if "python" in content_lower:
                found.add("Python")
            if "node" in content_lower:
                found.add("Node.js")
            if "nginx" in content_lower:
                found.add("Linux")

        if filename == "docker-compose.yml":
            found.add("Docker")
            if "postgres" in content_lower:
                found.add("PostgreSQL")
            if "redis" in content_lower:
                found.add("Redis")
            if "mongo" in content_lower:
                found.add("MongoDB")

        return found

    def _extract_skills_from_readme(
        self, readme: str, master_skills: List[str]
    ) -> set:
        """Extract skill mentions from README content."""
        return find_skills(readme) & set(master_skills)

    # -----------------------------------------------------------------
    #  Code Quality Analysis — Fetch and analyze actual source files
    # -----------------------------------------------------------------
    async def get_repo_tree(self, username: str, repo_name: str) -> List[Dict]:
        """Fetch the recursive file tree for a repository."""
        response = await self._get(
            f"{self.API_BASE}/repos/{username}/{repo_name}/git/trees/HEAD",
            params={"recursive": "1"},
        )
        return response.json().get("tree", []) if response else []

    def _select_analysis_files(self, tree: List[Dict], max_files: int = 3) -> List[str]:
        """Select the best source code files from a repo tree for quality analysis."""
        candidates = []
        for item in tree:
            if item.get("type") != "blob":
                continue
            path = item.get("path", "")
            size = item.get("size", 0)
            if not is_code_file(path):
                continue
            if should_skip_path(path):
                continue
            if size < 200 or size > 50000:  # skip tiny or huge files
                continue
            # Prefer files in src/app/lib directories
            priority = 0
            path_lower = path.lower()
            if any(d in path_lower for d in ["src/", "app/", "lib/", "core/", "api/"]):
                priority += 2
            if size > 1000:
                priority += 1
            if size > 3000:
                priority += 1
            candidates.append((path, size, priority))

        # Sort by priority desc, then size desc
        candidates.sort(key=lambda x: (-x[2], -x[1]))
        return [c[0] for c in candidates[:max_files]]

    async def analyze_code_quality_from_repos(
        self, username: str, repos: List[Dict], max_repos: int = 5,
        max_files_per_repo: int = 3, max_files: int = 15,
    ) -> Dict:
        """
        Fetch and analyze actual source code files from top repos.
        Returns aggregated code quality scores.
        """
        logger.info(f"[GitHubAnalyzer] Starting code quality analysis for {username}")

        all_file_results = []
        total_scores = {"speed": 0, "complexity": 0, "flexibility": 0,
                        "code_quality": 0, "best_practices": 0}
        valid_count = 0

        # Fetch trees for top repos concurrently
        selected_repos = repos[:max_repos]
        tree_tasks = [self.get_repo_tree(username, r["name"]) for r in selected_repos]
        trees = await asyncio.gather(*tree_tasks)

        # For each repo, select files and fetch content
        fetch_meta = []  # (repo_name, file_path, position within the repo)
        for repo, tree in zip(selected_repos, trees):
            if not tree:
                continue
            files = self._select_analysis_files(tree, max_files=max_files_per_repo)
            for position, file_path in enumerate(files):
                fetch_meta.append((repo["name"], file_path, position))

        if not fetch_meta:
            logger.info("[GitHubAnalyzer] No analyzable source files found")
            return {}

        # One file per repo first, so a small cap still covers several repos
        fetch_meta.sort(key=lambda m: m[2])
        fetch_meta = fetch_meta[:max_files]
        file_contents = await asyncio.gather(*[
            self._get_file_content(username, repo_name, path) for repo_name, path, _ in fetch_meta
        ])

        # Analyze each file with LLM
        for (repo_name, file_path, _), content in zip(fetch_meta, file_contents):
            if not content or len(content.strip()) < 100:
                continue
            language = detect_language(file_path)
            result = await asyncio.to_thread(
                analyze_code_quality,
                code=content,
                language=language,
                context="github",
                filename=f"{repo_name}/{file_path}",
            )
            if result:
                all_file_results.append({
                    "repo": repo_name,
                    "file": file_path,
                    "language": language,
                    "scores": result,
                })
                for dim in total_scores:
                    total_scores[dim] += result.get(dim, {}).get("score", 0)
                valid_count += 1

        if valid_count == 0:
            logger.info("[GitHubAnalyzer] No files could be analyzed for code quality")
            return {}

        # Compute aggregate scores
        aggregate = {}
        for dim in total_scores:
            avg = round(total_scores[dim] / valid_count, 1)
            aggregate[dim] = {"score": avg, "notes": f"Average across {valid_count} files"}

        dim_scores = [aggregate[d]["score"] for d in total_scores]
        aggregate["overall_score"] = round(sum(dim_scores) / len(dim_scores), 1)
        aggregate["files_analyzed"] = valid_count
        aggregate["per_file"] = all_file_results

        logger.info(f"[GitHubAnalyzer] Code quality analysis complete — "
                    f"{valid_count} files, overall: {aggregate['overall_score']}/10")

        return aggregate

    # -----------------------------------------------------------------
    #  Commit Activity Analysis (async)
    # -----------------------------------------------------------------
    async def _get_commit_activity(self, username: str) -> Dict:
        """Get commit activity stats for the user."""
        url = f"{self.API_BASE}/users/{username}/events/public"
        try:
            client = await self._get_client()
            response = await client.get(url, params={"per_page": 100})
            if response.status_code != 200:
                return {"total_recent_events": 0, "push_events": 0, "active_days": 0}

            events = response.json()
            push_events = [e for e in events if e.get("type") == "PushEvent"]
            unique_dates = set()
            total_commits = 0
            for event in push_events:
                date = event.get("created_at", "")[:10]
                if date:
                    unique_dates.add(date)
                commits = event.get("payload", {}).get("commits", [])
                total_commits += len(commits)

            return {
                "total_recent_events": len(events),
                "push_events": len(push_events),
                "total_commits": total_commits,
                "active_days": len(unique_dates),
            }
        except Exception:
            return {"total_recent_events": 0, "push_events": 0, "active_days": 0}
