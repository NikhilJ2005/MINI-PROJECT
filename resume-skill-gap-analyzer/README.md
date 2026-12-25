# Resume Skill Gap Analyzer

An AI-powered recruiting platform that analyzes resumes and GitHub profiles to identify skill gaps for target job roles. Features ML-based skill prediction, Groq LLM integration, and a modern React dashboard.

---

## Key Features

- **Multi-format Resume Parsing**: PDF, DOCX, and TXT support with spaCy NLP + regex extraction
- **GitHub Deep Analysis**: Analyzes repos, languages, topics, dependencies, and READMEs
- **300+ Skills Database**: Comprehensive skills master with alias/synonym resolution (JS→JavaScript, k8s→Kubernetes)
- **20 Job Roles**: From Data Scientist to Blockchain Developer
- **ML Skill Prediction**: Logistic Regression + Decision Tree ensemble with cross-validation
- **Groq LLM Integration** (optional): AI-enhanced skill extraction, resume coaching, interview prep, and learning paths
- **Batch Analysis**: Upload multiple resumes, rank candidates automatically
- **Candidate Comparison**: Side-by-side radar chart comparison
- **PDF/CSV Export**: Download analysis reports
- **Dark Mode**: Full theme support with keyboard shortcuts
- **Docker Support**: One-command deployment with docker-compose
- **Rate Limiting**: API protection with slowapi

---

## Architecture

```
┌─────────────────────────────────────────────────────────────────────┐
│                    REACT FRONTEND (Vite + JSX)                       │
│   Upload Resume + GitHub Username + Target Role  →  [Analyze]        │
│   Tabs: Analyze│Batch│Candidates│Rankings│Compare│JD Parser│Dashboard │
└──────────────────────────────┬──────────────────────────────────────┘
                               │  POST /analyze
                               ▼
┌─────────────────────────────────────────────────────────────────────┐
│                      FASTAPI BACKEND (main.py)                       │
│                                                                      │
│  ┌──────────────┐   ┌──────────────────┐   ┌───────────────────┐    │
│  │ Resume Parser │   │ GitHub Analyzer  │   │  Skills Master    │    │
│  │(spaCy+Regex+ │   │ (REST API v3 +   │   │  300+ skills      │    │
│  │ DOCX+Aliases)│   │  Deep Analysis)  │   │  + 20 Job Roles   │    │
│  └──────┬───────┘   └────────┬─────────┘   └─────────┬─────────┘    │
│         │                    │                        │              │
│         ▼                    ▼                        ▼              │
│  ┌──────────────────────────────────────────────────────────────┐    │
│  │         Feature Engineering → ML Models → Gap Analysis       │    │
│  └──────────────────────────┬───────────────────────────────────┘    │
│                              │                                       │
│  ┌──────────────────────────▼───────────────────────────────────┐    │
│  │     Groq LLM (Optional) — gpt-oss via Groq Cloud            │    │
│  │  AI Skill Extraction│Resume Coach│Interview Prep│Learn Path  │    │
│  └──────────────────────────┬───────────────────────────────────┘    │
│                              ▼                                       │
│  ┌──────────────────────────────────────────────────────────────┐    │
│  │              Report Generator + SQLite Database               │    │
│  └──────────────────────────┬───────────────────────────────────┘    │
└──────────────────────────────┼──────────────────────────────────────┘
                               ▼
┌─────────────────────────────────────────────────────────────────────┐
│                     RESULTS DASHBOARD                                │
│  Score Card│Radar Chart│Skill Table│AI Coach│Interview Prep│Learn   │
└─────────────────────────────────────────────────────────────────────┘
```

---

## Setup Instructions

### Option A: Railway (Recommended for Hosting — $5/mo)

1. Go to [railway.app](https://railway.app) → **New Project** → **Deploy from GitHub Repo** and pick this repo. The root `Dockerfile` builds the frontend and backend into one service.
2. Under **Variables**, add `RECRUITER_PASSWORD`, `GITHUB_TOKEN` and `GROQ_API_KEY`.
3. Attach a **volume** mounted at `/data`, and add the variable `RAILWAY_RUN_UID=0` so the app can write to it. Without a volume, every redeploy deletes all candidates.
   Do not mount it at `/app/data`: that hides the app's own data files and it will not start.

> Railway gives $5 free trial credit (no card needed). The $5/mo Hobby plan provides 8GB RAM and no cold starts.

### Option B: Docker (Local)

```bash
git clone <repo-url>
cd resume-skill-gap-analyzer
cp backend/.env.example backend/.env   # then add your keys
docker-compose up --build
```
- Backend: http://localhost:8000
- Frontend: http://localhost:5173

### Option C: Manual Setup

#### 1. Backend (Manual)
```bash
cd backend
pip install -r requirements.txt
python -m spacy download en_core_web_sm

# Configure environment
cp .env.example .env
# Edit .env: add RECRUITER_PASSWORD, GITHUB_TOKEN and GROQ_API_KEY

uvicorn main:app --reload --port 8000
```

#### 2. Frontend (Manual)
```bash
cd frontend
npm install
npm run dev
```

### Environment Variables

| Variable | Required | Description |
|----------|----------|-------------|
| `RECRUITER_PASSWORD` | For recruiter features | Password for the recruiter area. Without it, that area stays locked |
| `GITHUB_TOKEN` | Recommended | GitHub personal access token (60→5000 req/hr) |
| `GROQ_API_KEY` | No | Groq Cloud API key for LLM features |
| `GROQ_MODELS` | No | Groq models to use, best first |
| `GITHUB_CODE_REVIEW_FILES` | No | GitHub files per analysis for AI code review (default `0`, off) |
| `DATA_DIR` | No | Database folder. Not needed with a Railway volume |
| `CORS_ORIGINS` | No | Extra allowed origins, if the frontend is on another domain |
| `ENABLE_UNSAFE_CODE_RUNNER` | No | Runs submitted code on the server. **Local use only** |

---

## API Endpoints

Recruiter endpoints need an `Authorization: Bearer <token>` header from `/login`.

| Method | Path | Access | Description |
|--------|------|--------|-------------|
| GET | `/health` | Public | Health check |
| GET | `/config` | Public | Which features are turned on |
| POST | `/login` | Public | Recruiter sign-in |
| GET | `/job-roles`, `/skills-master` | Public | Job roles and skills |
| POST | `/analyze`, `/analyze-text` | Public | Analyze one resume (file or text) |
| POST | `/parse-job-description` | Public | Extract skills from a job description |
| GET | `/analysis/{id}`, `/export/pdf/{id}` | Report owner or recruiter | Full report, or as PDF |
| POST | `/analyze-batch` | Recruiter | Analyze up to 50 resumes |
| GET | `/candidates`, `/candidates/{id}` | Recruiter | Candidate list and detail |
| DELETE | `/candidates/{id}` | Recruiter | Delete a candidate |
| GET | `/rankings/{role}`, `/dashboard` | Recruiter | Rankings and analytics |
| POST | `/compare` | Recruiter | Side-by-side comparison |
| GET | `/export/batch-csv/{id}`, `/export/candidates-csv` | Recruiter | CSV exports |
| POST | `/model-retrain` | Recruiter | Retrain the ML models |

A report's owner sends the `access_token` they got from `/analyze` as an `X-Analysis-Token` header.

---

## Groq LLM Integration

When `GROQ_API_KEY` is set, the app activates AI-powered features using `gpt-oss-120b`, falling back to `gpt-oss-20b`:

1. **Smart Skill Extraction**: Detects implied skills regex misses (e.g., "built distributed system" → Kafka, microservices)
2. **AI Resume Coach**: Personalized improvement tips, bullet point suggestions, ATS keyword recommendations
3. **Interview Prep**: Role-specific questions based on skill gaps and unproven claims
4. **Learning Path**: Prioritized weekly plan with specific resources and project ideas

All LLM features are **optional** — the app works fully without them.

---

## How the ML Models Work

### Ensemble Approach
- **Logistic Regression**: Calibrated confidence scores (0-100%) per skill
- **Decision Tree** (max depth 15): Interpretable rules + feature importance
- Trained on HuggingFace resume data plus simulated candidates
- The training labels come from hand-written rules, so the reported accuracy shows how well the models learned those rules, not how well they predict hiring results

### Skill Gap Scoring
1. **Match Score**: each required skill earns 1.0 if it is on both the resume and GitHub, or 0.4 if only on the resume. If GitHub cannot be reached, resume skills earn full credit and the report says so
2. **Per-Skill Status**: Strong | Claimed | Unclaimed (GitHub only) | Missing
3. **Confidence**: Average ML probability across required skills

---

## Project Structure

```
resume-skill-gap-analyzer/
├── backend/
│   ├── main.py                      # FastAPI app with 19 endpoints
│   ├── requirements.in              # Direct Python dependencies (edit this one)
│   ├── requirements.txt             # Exact versions, generated from requirements.in
│   ├── .env                         # API keys (gitignored)
│   ├── modules/
│   │   ├── auth.py                  # Recruiter sign-in and report access
│   │   ├── resume_parser.py         # PDF/DOCX/TXT + skill extraction + aliases
│   │   ├── github_analyzer.py       # GitHub API deep analysis
│   │   ├── feature_engineering.py   # ML feature vectors
│   │   ├── ml_model.py             # LR + DT ensemble
│   │   ├── skill_gap_analyzer.py   # Gap computation
│   │   ├── report_generator.py     # Report compilation
│   │   ├── groq_llm.py            # Groq LLM integration
│   │   └── database.py            # SQLite persistence
│   └── data/
│       ├── skills_master.json      # 300+ skills across 6 categories
│       ├── job_roles.json          # 20 job roles with requirements
│       ├── skill_aliases.json      # 150+ alias→canonical mappings
│       └── dataset_loader.py       # HuggingFace dataset integration
├── frontend/
│   ├── src/
│   │   ├── App.jsx                 # Main app with 7 tabs + dark mode
│   │   ├── Results.jsx             # Analysis results + AI sections
│   │   ├── ErrorBoundary.jsx       # Error recovery component
│   │   └── ... (18 components)
│   └── package.json
├── Dockerfile                       # Backend Docker image
├── docker-compose.yml              # Full stack deployment
├── sample_resumes/                 # Test resume files
└── README.md
```

---

## Keyboard Shortcuts

| Shortcut | Action |
|----------|--------|
| `Alt+1-7` | Switch tabs |
| `Alt+N` | New analysis |
| `Alt+D` | Toggle dark mode |
| `Ctrl+Enter` | Submit form |
| `Escape` | Clear results |
