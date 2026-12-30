"""
=============================================================================
 Database Module — Candidate & Analysis Storage
=============================================================================
 Provides persistent storage for:
   - Candidates (name, email, resume text, GitHub URL)
   - Analyses (per-candidate, per-role analysis results)
   - Batch jobs (multi-resume analysis sessions)

 Uses Postgres when DATABASE_URL is set, otherwise a SQLite file. See modules/sql.py.
=============================================================================
"""

import json
import os
import time
from typing import Dict, List, Optional

from loguru import logger

from modules.sql import Postgres, Sqlite

_LOCAL_DATA_DIR = os.path.join(os.path.dirname(os.path.dirname(__file__)), "data")


def resolve_db_path() -> str:
    """
    Pick where the SQLite file lives.

    DATA_DIR wins, then Railway's attached volume, then the local data folder.
    An unwritable folder falls back to the local one so the site still starts,
    but that copy is lost on the next redeploy, hence the loud error.
    """
    wanted = os.getenv("DATA_DIR") or os.getenv("RAILWAY_VOLUME_MOUNT_PATH")
    if wanted:
        try:
            os.makedirs(wanted, exist_ok=True)
            if os.access(wanted, os.W_OK | os.X_OK):
                return os.path.join(wanted, "recruiting.db")
        except OSError:
            pass
        logger.error(
            f"[Database] Cannot write to {wanted}. Using temporary storage instead: "
            "DATA WILL BE LOST ON REDEPLOY. On Railway, link a Postgres database (DATABASE_URL)."
        )
    return os.path.join(_LOCAL_DATA_DIR, "recruiting.db")


class Database:
    """Stores candidates and their analyses."""

    def __init__(self, db_path: Optional[str] = None) -> None:
        url = "" if db_path else os.getenv("DATABASE_URL", "").strip()
        if url:
            self._engine, self.storage = Postgres(url), "postgres"
        else:
            path = db_path or resolve_db_path()
            os.makedirs(os.path.dirname(path), exist_ok=True)
            self._engine = Sqlite(path)
            kept = os.path.dirname(path) != _LOCAL_DATA_DIR
            self.storage = "file" if kept else "temporary file"
            if not kept and os.getenv("RAILWAY_ENVIRONMENT_NAME"):
                logger.error("[Database] Data will be LOST on every deploy. Set DATABASE_URL to keep it.")
        self._connect, self._single = self._engine.connect, self._engine.single
        self._init_tables()
        logger.info(f"[Database] Ready, using {self.storage}")

    def close(self) -> None:
        self._engine.close()

    def _init_tables(self):
        with self._connect() as conn:
            if conn.is_postgres:
                # During a deploy, the old and new version can start side by side.
                conn.execute("SELECT pg_advisory_xact_lock(7205759)")
            conn.script("""
                CREATE TABLE IF NOT EXISTS candidates (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    name TEXT DEFAULT '',
                    email TEXT DEFAULT '',
                    phone TEXT DEFAULT '',
                    education TEXT DEFAULT '',
                    github_username TEXT DEFAULT '',
                    github_url TEXT DEFAULT '',
                    linkedin_url TEXT DEFAULT '',
                    resume_text TEXT DEFAULT '',
                    resume_filename TEXT DEFAULT '',
                    extracted_skills TEXT DEFAULT '[]',
                    created_at DOUBLE PRECISION NOT NULL
                );

                CREATE TABLE IF NOT EXISTS analyses (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    candidate_id INTEGER NOT NULL,
                    target_role TEXT NOT NULL,
                    match_score DOUBLE PRECISION DEFAULT 0,
                    gap_score DOUBLE PRECISION DEFAULT 0,
                    confidence DOUBLE PRECISION DEFAULT 0,
                    composite_score DOUBLE PRECISION DEFAULT 0,
                    report_json TEXT DEFAULT '{}',
                    github_skills TEXT DEFAULT '[]',
                    missing_skills TEXT DEFAULT '[]',
                    code_quality_json TEXT DEFAULT NULL,
                    analyzed_at DOUBLE PRECISION NOT NULL,
                    FOREIGN KEY (candidate_id) REFERENCES candidates(id) ON DELETE CASCADE
                );

                CREATE TABLE IF NOT EXISTS batch_jobs (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    target_role TEXT NOT NULL,
                    total_candidates INTEGER DEFAULT 0,
                    completed INTEGER DEFAULT 0,
                    status TEXT DEFAULT 'pending',
                    created_at DOUBLE PRECISION NOT NULL,
                    completed_at DOUBLE PRECISION
                );

                CREATE TABLE IF NOT EXISTS batch_results (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    batch_id INTEGER NOT NULL,
                    candidate_id INTEGER NOT NULL,
                    analysis_id INTEGER NOT NULL,
                    rank INTEGER DEFAULT 0,
                    FOREIGN KEY (batch_id) REFERENCES batch_jobs(id) ON DELETE CASCADE,
                    FOREIGN KEY (candidate_id) REFERENCES candidates(id) ON DELETE CASCADE,
                    FOREIGN KEY (analysis_id) REFERENCES analyses(id) ON DELETE CASCADE
                );

                CREATE INDEX IF NOT EXISTS idx_analyses_candidate
                    ON analyses(candidate_id);
                CREATE INDEX IF NOT EXISTS idx_analyses_role
                    ON analyses(target_role);
                CREATE INDEX IF NOT EXISTS idx_analyses_score
                    ON analyses(match_score DESC);
                CREATE INDEX IF NOT EXISTS idx_batch_results_batch
                    ON batch_results(batch_id);
                CREATE INDEX IF NOT EXISTS idx_candidates_github
                    ON candidates(github_username);
                CREATE INDEX IF NOT EXISTS idx_candidates_email
                    ON candidates(email);
                CREATE INDEX IF NOT EXISTS idx_batch_results_analysis
                    ON batch_results(analysis_id);
            """)

            if not conn.is_postgres:
                # Columns added after the first release. Postgres always had them.
                existing = {c["name"] for c in conn.execute("PRAGMA table_info(analyses)").fetchall()}
                if "composite_score" not in existing:
                    conn.execute("ALTER TABLE analyses ADD COLUMN composite_score DOUBLE PRECISION DEFAULT 0")
                if "code_quality_json" not in existing:
                    conn.execute("ALTER TABLE analyses ADD COLUMN code_quality_json TEXT DEFAULT NULL")
            conn.execute("CREATE INDEX IF NOT EXISTS idx_analyses_composite ON analyses(composite_score DESC)")

            # Code submissions table for code challenge feature
            conn.script("""
                CREATE TABLE IF NOT EXISTS code_submissions (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    candidate_id INTEGER,
                    analysis_id INTEGER,
                    challenge_id TEXT NOT NULL,
                    language TEXT DEFAULT '',
                    submitted_code TEXT NOT NULL,
                    code_quality_json TEXT DEFAULT '{}',
                    submitted_at DOUBLE PRECISION NOT NULL,
                    FOREIGN KEY (candidate_id) REFERENCES candidates(id) ON DELETE CASCADE,
                    FOREIGN KEY (analysis_id) REFERENCES analyses(id) ON DELETE CASCADE
                )
            """)

            conn.execute("""
                CREATE TABLE IF NOT EXISTS custom_roles (
                    name TEXT PRIMARY KEY,
                    role_json TEXT NOT NULL,
                    updated_at DOUBLE PRECISION NOT NULL
                )
            """)
            conn.execute("""
                CREATE TABLE IF NOT EXISTS app_settings (
                    key TEXT PRIMARY KEY,
                    value TEXT NOT NULL
                )
            """)

    # -----------------------------------------------------------------
    #  Settings & custom roles
    # -----------------------------------------------------------------
    def get_or_create_setting(self, key: str, default: str) -> str:
        """Return the stored value, saving `default` first if there is none."""
        with self._connect() as conn:
            conn.execute(
                "INSERT INTO app_settings (key, value) VALUES (?, ?) ON CONFLICT (key) DO NOTHING",
                (key, default),
            )
            return conn.execute(
                "SELECT value FROM app_settings WHERE key = ?", (key,)
            ).fetchone()["value"]

    def save_custom_role(self, name: str, role: Dict) -> None:
        with self._connect() as conn:
            conn.execute("""
                INSERT INTO custom_roles (name, role_json, updated_at) VALUES (?, ?, ?)
                ON CONFLICT(name) DO UPDATE SET
                    role_json = excluded.role_json, updated_at = excluded.updated_at
            """, (name, json.dumps(role), time.time()))

    def get_custom_roles(self) -> Dict[str, Dict]:
        with self._connect() as conn:
            rows = conn.execute("SELECT name, role_json FROM custom_roles").fetchall()
            return {r["name"]: json.loads(r["role_json"]) for r in rows}

    # -----------------------------------------------------------------
    #  Candidate CRUD
    # -----------------------------------------------------------------
    def insert_candidate(self, candidate_data: Dict) -> int:
        with self._connect() as conn:
            new_id = conn.insert("""
                INSERT INTO candidates
                    (name, email, phone, education, github_username, github_url,
                     linkedin_url, resume_text, resume_filename, extracted_skills, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """, (
                candidate_data.get("name", ""),
                candidate_data.get("email", ""),
                candidate_data.get("phone", ""),
                candidate_data.get("education", ""),
                candidate_data.get("github_username", ""),
                candidate_data.get("github_url", ""),
                candidate_data.get("linkedin_url", ""),
                candidate_data.get("resume_text", ""),
                candidate_data.get("resume_filename", ""),
                json.dumps(candidate_data.get("extracted_skills", [])),
                time.time(),
            ))
            return new_id

    def get_candidate(self, candidate_id: int) -> Optional[Dict]:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM candidates WHERE id = ?", (candidate_id,)
            ).fetchone()
            if row:
                d = dict(row)
                d["extracted_skills"] = json.loads(d["extracted_skills"] or "[]")
                return d
            return None

    def get_all_candidates(self, limit: int = 100, offset: int = 0) -> List[Dict]:
        """List candidates, newest first. Leaves out the full resume text."""
        with self._connect() as conn:
            rows = conn.execute("""
                SELECT id, name, email, phone, education, github_username, github_url,
                       linkedin_url, resume_filename, extracted_skills, created_at
                FROM candidates ORDER BY created_at DESC LIMIT ? OFFSET ?
            """, (limit, offset)).fetchall()
            results = []
            for row in rows:
                d = dict(row)
                d["extracted_skills"] = json.loads(d["extracted_skills"] or "[]")
                results.append(d)
            return results

    def delete_candidate(self, candidate_id: int) -> bool:
        with self._connect() as conn:
            cursor = conn.execute(
                "DELETE FROM candidates WHERE id = ?", (candidate_id,)
            )
            return cursor.rowcount > 0

    def delete_candidates_before(self, cutoff: float) -> int:
        with self._connect() as conn:
            return conn.execute("DELETE FROM candidates WHERE created_at < ?", (cutoff,)).rowcount

    def get_candidate_count(self) -> int:
        with self._connect() as conn:
            row = conn.execute("SELECT COUNT(*) as cnt FROM candidates").fetchone()
            return row["cnt"]

    # -----------------------------------------------------------------
    #  Analysis CRUD
    # -----------------------------------------------------------------
    def insert_analysis(self, analysis_data: Dict) -> int:
        with self._connect() as conn:
            new_id = conn.insert("""
                INSERT INTO analyses
                    (candidate_id, target_role, match_score, gap_score,
                     confidence, composite_score, report_json, github_skills, missing_skills, analyzed_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """, (
                analysis_data["candidate_id"],
                analysis_data["target_role"],
                analysis_data.get("match_score", 0),
                analysis_data.get("gap_score", 0),
                analysis_data.get("confidence", 0),
                analysis_data.get("composite_score", 0),
                json.dumps(analysis_data.get("report", {})),
                json.dumps(analysis_data.get("github_skills", [])),
                json.dumps(analysis_data.get("missing_skills", [])),
                time.time(),
            ))
            return new_id

    def get_analyses_for_candidate(self, candidate_id: int) -> List[Dict]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM analyses WHERE candidate_id = ? ORDER BY analyzed_at DESC",
                (candidate_id,),
            ).fetchall()
            results = []
            for row in rows:
                d = dict(row)
                d["report_json"] = json.loads(d["report_json"] or "{}")
                d["github_skills"] = json.loads(d["github_skills"] or "[]")
                d["missing_skills"] = json.loads(d["missing_skills"] or "[]")
                results.append(d)
            return results

    def get_analysis(self, analysis_id: int) -> Optional[Dict]:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM analyses WHERE id = ?", (analysis_id,)
            ).fetchone()
            if row:
                d = dict(row)
                d["report_json"] = json.loads(d["report_json"] or "{}")
                d["github_skills"] = json.loads(d["github_skills"] or "[]")
                d["missing_skills"] = json.loads(d["missing_skills"] or "[]")
                return d
            return None

    # -----------------------------------------------------------------
    #  Ranking — Get top candidates for a role
    # -----------------------------------------------------------------
    @staticmethod
    def _score_basis(conn) -> str:
        """SQL for one field inside the saved report."""
        if conn.is_postgres:
            return "a.report_json::json #>> '{executive_summary,score_basis}'"
        return "json_extract(a.report_json, '$.executive_summary.score_basis')"

    def get_ranked_candidates(
        self, target_role: str, limit: int = 50
    ) -> List[Dict]:
        """
        Rank candidates by their latest analysis for a role.

        Every upload creates a new candidate row, so rows sharing an email are
        treated as one person here.
        """
        with self._connect() as conn:
            rows = conn.execute(f"""
                WITH latest AS (
                    SELECT a.id, ROW_NUMBER() OVER (
                        PARTITION BY COALESCE(NULLIF(LOWER(TRIM(c.email)), ''), '#' || c.id)
                        ORDER BY a.analyzed_at DESC, a.id DESC
                    ) AS age_rank
                    FROM analyses a
                    JOIN candidates c ON c.id = a.candidate_id
                    WHERE a.target_role = ?
                )
                SELECT
                    c.id as candidate_id,
                    c.name,
                    c.email,
                    c.phone,
                    c.github_username,
                    c.linkedin_url,
                    c.education,
                    c.extracted_skills,
                    a.id as analysis_id,
                    a.match_score,
                    a.gap_score,
                    a.confidence,
                    a.composite_score,
                    a.github_skills,
                    a.missing_skills,
                    {self._score_basis(conn)} as score_basis,
                    a.analyzed_at
                FROM latest
                JOIN analyses a ON a.id = latest.id
                JOIN candidates c ON c.id = a.candidate_id
                WHERE latest.age_rank = 1
                ORDER BY a.composite_score DESC, a.match_score DESC, a.confidence DESC
                LIMIT ?
            """, (target_role, limit)).fetchall()

            results = []
            for i, row in enumerate(rows):
                d = dict(row)
                d["rank"] = i + 1
                extracted = json.loads(d.pop("extracted_skills", "[]") or "[]")
                github_sk = json.loads(d.pop("github_skills", "[]") or "[]")
                d["missing_skills"] = json.loads(d["missing_skills"] or "[]")
                d["resume_skills_count"] = len(extracted)
                d["github_skills_count"] = len(github_sk)
                d["missing_count"] = len(d["missing_skills"])
                results.append(d)
            return results

    # -----------------------------------------------------------------
    #  Batch Jobs
    # -----------------------------------------------------------------
    def create_batch_job(self, target_role: str, total: int) -> int:
        with self._connect() as conn:
            new_id = conn.insert("""
                INSERT INTO batch_jobs (target_role, total_candidates, status, created_at)
                VALUES (?, ?, 'processing', ?)
            """, (target_role, total, time.time()))
            return new_id

    def add_batch_result(
        self, batch_id: int, candidate_id: int, analysis_id: int, rank: int
    ):
        with self._connect() as conn:
            conn.execute("""
                INSERT INTO batch_results (batch_id, candidate_id, analysis_id, rank)
                VALUES (?, ?, ?, ?)
            """, (batch_id, candidate_id, analysis_id, rank))
            conn.execute("""
                UPDATE batch_jobs SET completed = completed + 1 WHERE id = ?
            """, (batch_id,))

    def complete_batch_job(self, batch_id: int):
        with self._connect() as conn:
            conn.execute("""
                UPDATE batch_jobs
                SET status = 'completed', completed_at = ?
                WHERE id = ?
            """, (time.time(), batch_id))

    def get_batch_job(self, batch_id: int) -> Optional[Dict]:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM batch_jobs WHERE id = ?", (batch_id,)
            ).fetchone()
            if not row:
                return None
            job = dict(row)

            results = conn.execute(f"""
                SELECT
                    br.rank,
                    c.id as candidate_id, c.name, c.email, c.github_username,
                    c.resume_filename as filename, c.extracted_skills,
                    a.id as analysis_id, a.match_score, a.gap_score, a.confidence,
                    a.composite_score, a.github_skills, a.missing_skills,
                    {self._score_basis(conn)} as score_basis
                FROM batch_results br
                JOIN candidates c ON c.id = br.candidate_id
                JOIN analyses a ON a.id = br.analysis_id
                WHERE br.batch_id = ?
                ORDER BY br.rank ASC
            """, (batch_id,)).fetchall()

            job["results"] = []
            for r in results:
                d = dict(r)
                d["missing_required"] = json.loads(d.pop("missing_skills") or "[]")
                d["missing_count"] = len(d["missing_required"])
                d["resume_skills_count"] = len(json.loads(d.pop("extracted_skills") or "[]"))
                d["github_skills_count"] = len(json.loads(d.pop("github_skills") or "[]"))
                job["results"].append(d)
            return job

    # -----------------------------------------------------------------
    #  Comparison
    # -----------------------------------------------------------------
    def get_candidates_comparison(
        self, candidate_ids: List[int], target_role: str
    ) -> List[Dict]:
        if not candidate_ids:
            return []
        placeholders = ",".join("?" * len(candidate_ids))
        with self._connect() as conn:
            rows = conn.execute(f"""
                SELECT
                    c.id as candidate_id, c.name, c.email, c.github_username,
                    c.education, c.extracted_skills,
                    a.id as analysis_id, a.match_score, a.gap_score,
                    a.confidence, a.github_skills, a.missing_skills,
                    a.report_json
                FROM candidates c
                LEFT JOIN analyses a ON a.candidate_id = c.id AND a.target_role = ?
                WHERE c.id IN ({placeholders})
                ORDER BY a.match_score DESC NULLS LAST
            """, [target_role] + candidate_ids).fetchall()

            results = []
            for row in rows:
                d = dict(row)
                d["extracted_skills"] = json.loads(d["extracted_skills"] or "[]")
                d["github_skills"] = json.loads(d["github_skills"] or "[]")
                d["missing_skills"] = json.loads(d["missing_skills"] or "[]")
                d["report_json"] = json.loads(d["report_json"] or "{}")
                results.append(d)
            return results

    # -----------------------------------------------------------------
    #  Analysis History (for sidebar)
    # -----------------------------------------------------------------
    def get_recent_analyses(self, limit: int = 50) -> List[Dict]:
        """Get recent analyses with candidate info for the history sidebar."""
        with self._connect() as conn:
            rows = conn.execute("""
                SELECT
                    a.id as analysis_id,
                    a.candidate_id,
                    c.name as candidate_name,
                    c.resume_filename,
                    a.target_role,
                    a.match_score,
                    a.confidence,
                    a.analyzed_at
                FROM analyses a
                JOIN candidates c ON c.id = a.candidate_id
                ORDER BY a.analyzed_at DESC
                LIMIT ?
            """, (limit,)).fetchall()
            return [dict(r) for r in rows]

    def get_analysis_by_id(self, analysis_id: int) -> Optional[Dict]:
        """Get a single analysis with full report_json by ID."""
        with self._connect() as conn:
            row = conn.execute("""
                SELECT
                    a.*,
                    c.name as candidate_name,
                    c.email as candidate_email,
                    c.github_username,
                    c.resume_filename
                FROM analyses a
                JOIN candidates c ON c.id = a.candidate_id
                WHERE a.id = ?
            """, (analysis_id,)).fetchone()
            if row:
                d = dict(row)
                d["report_json"] = json.loads(d["report_json"] or "{}")
                d["github_skills"] = json.loads(d["github_skills"] or "[]")
                d["missing_skills"] = json.loads(d["missing_skills"] or "[]")
                return d
            return None

    # -----------------------------------------------------------------
    #  Batch Inserts (for batch processing optimization)
    # -----------------------------------------------------------------
    def insert_candidate_batch(self, candidates: List[Dict]) -> List[int]:
        """Insert multiple candidates in a single transaction. Returns list of IDs."""
        ids = []
        with self._connect() as conn:
            for c in candidates:
                new_id = conn.insert("""
                    INSERT INTO candidates
                        (name, email, phone, education, github_username, github_url,
                         linkedin_url, resume_text, resume_filename, extracted_skills, created_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """, (
                    c.get("name", ""), c.get("email", ""), c.get("phone", ""),
                    c.get("education", ""), c.get("github_username", ""),
                    c.get("github_url", ""), c.get("linkedin_url", ""),
                    c.get("resume_text", ""), c.get("resume_filename", ""),
                    json.dumps(c.get("extracted_skills", [])), time.time(),
                ))
                ids.append(new_id)
        return ids

    def insert_analysis_batch(self, analyses: List[Dict]) -> List[int]:
        """Insert multiple analyses in a single transaction. Returns list of IDs."""
        ids = []
        with self._connect() as conn:
            for a in analyses:
                new_id = conn.insert("""
                    INSERT INTO analyses
                        (candidate_id, target_role, match_score, gap_score,
                         confidence, composite_score, report_json, github_skills, missing_skills, analyzed_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """, (
                    a["candidate_id"], a["target_role"],
                    a.get("match_score", 0), a.get("gap_score", 0),
                    a.get("confidence", 0), a.get("composite_score", 0),
                    json.dumps(a.get("report", {})),
                    json.dumps(a.get("github_skills", [])),
                    json.dumps(a.get("missing_skills", [])), time.time(),
                ))
                ids.append(new_id)
        return ids

    # -----------------------------------------------------------------
    #  Code Submissions
    # -----------------------------------------------------------------
    def insert_code_submission(self, submission_data: Dict) -> int:
        with self._connect() as conn:
            new_id = conn.insert("""
                INSERT INTO code_submissions
                    (candidate_id, analysis_id, challenge_id, language,
                     submitted_code, code_quality_json, submitted_at)
                VALUES (?, ?, ?, ?, ?, ?, ?)
            """, (
                submission_data.get("candidate_id"),
                submission_data.get("analysis_id"),
                submission_data["challenge_id"],
                submission_data.get("language", ""),
                submission_data["submitted_code"],
                json.dumps(submission_data.get("code_quality", {})),
                time.time(),
            ))
            return new_id

    def get_code_submissions_for_candidate(self, candidate_id: int) -> List[Dict]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM code_submissions WHERE candidate_id = ? ORDER BY submitted_at DESC",
                (candidate_id,),
            ).fetchall()
            results = []
            for row in rows:
                d = dict(row)
                d["code_quality_json"] = json.loads(d["code_quality_json"] or "{}")
                results.append(d)
            return results

    def update_analysis_code_quality(self, analysis_id: int, code_quality: Dict):
        with self._connect() as conn:
            conn.execute(
                "UPDATE analyses SET code_quality_json = ? WHERE id = ?",
                (json.dumps(code_quality), analysis_id),
            )

    # -----------------------------------------------------------------
    #  Stats
    # -----------------------------------------------------------------
    def get_dashboard_stats(self) -> Dict:
        with self._connect() as conn:
            candidates = conn.execute(
                "SELECT COUNT(*) as cnt FROM candidates"
            ).fetchone()["cnt"]
            analyses = conn.execute(
                "SELECT COUNT(*) as cnt FROM analyses"
            ).fetchone()["cnt"]
            batches = conn.execute(
                "SELECT COUNT(*) as cnt FROM batch_jobs"
            ).fetchone()["cnt"]

            avg_score_row = conn.execute(
                "SELECT AVG(match_score) as avg FROM analyses"
            ).fetchone()
            avg_score = round(avg_score_row["avg"] or 0, 1)

            top_roles = conn.execute("""
                SELECT target_role, COUNT(*) as cnt
                FROM analyses
                GROUP BY target_role
                ORDER BY cnt DESC
                LIMIT 5
            """).fetchall()

            # Recent activity (last 5 analyses)
            recent = conn.execute("""
                SELECT c.name, a.target_role, a.match_score, a.confidence, a.analyzed_at
                FROM analyses a
                JOIN candidates c ON c.id = a.candidate_id
                ORDER BY a.analyzed_at DESC
                LIMIT 5
            """).fetchall()

            # Top candidates (highest match scores)
            top_cands = conn.execute("""
                SELECT c.name, a.target_role, a.match_score, a.confidence
                FROM analyses a
                JOIN candidates c ON c.id = a.candidate_id
                ORDER BY a.match_score DESC, a.confidence DESC
                LIMIT 5
            """).fetchall()

            # Score distribution buckets
            score_dist = conn.execute("""
                SELECT
                    SUM(CASE WHEN match_score >= 75 THEN 1 ELSE 0 END) as excellent,
                    SUM(CASE WHEN match_score >= 50 AND match_score < 75 THEN 1 ELSE 0 END) as good,
                    SUM(CASE WHEN match_score >= 25 AND match_score < 50 THEN 1 ELSE 0 END) as fair,
                    SUM(CASE WHEN match_score < 25 THEN 1 ELSE 0 END) as poor
                FROM analyses
            """).fetchone()

            # Most common missing skills (aggregate from all analyses)
            all_missing_rows = conn.execute(
                "SELECT missing_skills FROM analyses WHERE missing_skills != '[]' ORDER BY analyzed_at DESC LIMIT 100"
            ).fetchall()
            skill_counts = {}
            for row in all_missing_rows:
                skills = json.loads(row["missing_skills"] or "[]")
                for s in skills:
                    skill_counts[s] = skill_counts.get(s, 0) + 1
            top_gaps = sorted(skill_counts.items(), key=lambda x: -x[1])[:10]

            return {
                "total_candidates": candidates,
                "total_analyses": analyses,
                "total_batches": batches,
                "average_match_score": avg_score,
                "top_roles": [{"role": r["target_role"], "count": r["cnt"]} for r in top_roles],
                "recent_activity": [
                    {"name": r["name"], "role": r["target_role"],
                     "match_score": r["match_score"], "confidence": r["confidence"],
                     "analyzed_at": r["analyzed_at"]}
                    for r in recent
                ],
                "top_candidates": [
                    {"name": r["name"], "role": r["target_role"],
                     "match_score": r["match_score"], "confidence": r["confidence"]}
                    for r in top_cands
                ],
                "score_distribution": {
                    "excellent": score_dist["excellent"] or 0,
                    "good": score_dist["good"] or 0,
                    "fair": score_dist["fair"] or 0,
                    "poor": score_dist["poor"] or 0,
                },
                "top_skill_gaps": [{"skill": s, "count": c} for s, c in top_gaps],
            }
