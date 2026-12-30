# Resume Skill Gap Analyzer

**"I got 50 resumes for one job. Who should I interview first, and why?"**

SkillSync ranks resumes against a job and shows the resume line behind every skill. It is made for small companies and college placement cells that sort resumes by hand. Candidates can also check their own resume against a role before they apply.

---

## What it does

**For recruiters**
- Paste a job description. The app suggests the skills, and you choose the must-haves
- Drop in up to 50 resumes at once: PDF, Word, text or a ZIP
- Get a ranked list with must-haves met, what is missing, and the proof for each skill
- Mark people as Shortlist, Maybe or Reject, add notes, and download an Excel file

**For candidates**
- See which skills a role needs that your resume does not show
- Get AI resume tips, likely interview questions and a learning path (needs a Groq key)
- Skills found on your GitHub are marked as verified. GitHub never lowers a score

**Demo sign-in:** one click, with no email or password. Each visitor gets a private workspace that is deleted after 7 days.

---

## How ranking works

People are ordered by:
1. How many **must-haves** their resume shows
2. How many of those appear in a **job or project**, not only in a skills list
3. How many **nice-to-haves** it shows

People with equal results share a rank. There is no hidden score. The code is in `backend/modules/resume_match.py` and uses plain text matching, so it is fast and gives the same answer every time.

It reads words, not people. It can miss a skill that is described in an unusual way, and it cannot tell whether a claim is true, so a person should always check the proof and decide.

---

## Architecture

```
React (Vite) ──► FastAPI
                  ├── jobs_api.py       jobs, applicants, decisions, Excel export
                  │     ├── resume_parser.py   file → text, name, contact details
                  │     ├── resume_match.py    text → skills, proof and rank
                  │     └── job_store.py       private workspaces (Postgres or SQLite)
                  └── main.py           candidate analysis
                        └── parser → GitHub → ML models → gap analysis → Groq (optional) → report
```

---

## Setup Instructions

### Option A: Railway (Recommended for Hosting — $5/mo)

1. Go to [railway.app](https://railway.app) → **New Project** → **Deploy from GitHub Repo** and pick this repo. The root `Dockerfile` builds the frontend and backend into one service.
2. Under **Variables**, add `GROQ_API_KEY` and `GITHUB_TOKEN`. Both are optional.
3. Add a database so jobs and resumes survive a deploy: **+ Create → Database → PostgreSQL**. Then, in the **app's** Variables, add `DATABASE_URL` with the value `${{Postgres.DATABASE_URL}}` (use your database service's name if it isn't `Postgres`). The app creates its own tables.
   Keep the app and the database in the **same region** (each service's Settings → Region). Far apart, every page takes seconds.
4. Check it: open `/config` on your site. It should say `"storage": "postgres"`. If it says `"temporary file"`, step 3 is missing and every deploy deletes the data.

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
# Edit .env: add GROQ_API_KEY and GITHUB_TOKEN (both optional)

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
| `RECRUITER_PASSWORD` | No | Unlocks the older password-protected API below. The website does not use it |
| `GITHUB_TOKEN` | Recommended | GitHub personal access token (60→5000 req/hr) |
| `GROQ_API_KEY` | No | Groq Cloud API key for LLM features |
| `GROQ_MODELS` | No | Groq models to use, best first |
| `GITHUB_CODE_REVIEW_FILES` | No | GitHub files per analysis for AI code review (default `0`, off) |
| `DATABASE_URL` | On Railway | Postgres address. Without it, data goes into a SQLite file |
| `DATA_DIR` | No | Folder for the SQLite file |
| `CORS_ORIGINS` | No | Extra allowed origins, if the frontend is on another domain |
| `ENABLE_UNSAFE_CODE_RUNNER` | No | Runs submitted code on the server. **Local use only** |

---

## API Endpoints

Workspace endpoints need the token from `/demo/recruiter` in an `X-Workspace-Token` header. Password endpoints are the older API, which no longer has screens. They need an `Authorization: Bearer <token>` header from `/login`.

| Method | Path | Access | Description |
|--------|------|--------|-------------|
| GET | `/health` | Public | Health check |
| GET | `/config` | Public | Which features are turned on |
| POST | `/demo/recruiter` | Public | Open a private workspace with a sample job |
| GET, POST | `/jobs` | Workspace | List or create jobs |
| POST | `/jobs/suggest-skills` | Workspace | Suggest a title and skills from a job description |
| GET, PUT, DELETE | `/jobs/{id}` | Workspace | Ranked applicants, edit and re-rank, delete |
| POST | `/jobs/{id}/applicants` | Workspace | Add one resume |
| PATCH, DELETE | `/jobs/{id}/applicants/{id}` | Workspace | Save a decision or notes, remove a person |
| GET | `/jobs/{id}/applicants/{id}/resume` | Workspace | Resume text |
| GET | `/jobs/{id}/export` | Workspace | Excel file |
| DELETE | `/workspace` | Workspace | Delete everything in the workspace |
| POST | `/login` | Public | Password sign-in |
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

1. **AI Resume Coach**: improvement tips, stronger versions of your own bullet points, and keywords the role looks for. It is told not to invent achievements
2. **Interview Prep**: role-specific questions based on skill gaps and claims
3. **Learning Path**: a prioritized weekly plan with resources and project ideas

AI never adds skills to a resume or changes a score.

All LLM features are **optional** — the app works fully without them.

---

## How the ML Models Work

### Ensemble Approach
- **Logistic Regression**: Calibrated confidence scores (0-100%) per skill
- **Decision Tree** (max depth 15): Interpretable rules + feature importance
- Trained on simulated candidate profiles. `build_datasets.py` can add real resume data from HuggingFace if you retrain. It is run by hand and is not part of the deploy
- The training labels come from hand-written rules, so the reported accuracy shows how well the models learned those rules, not how well they predict hiring results

### Skill Gap Scoring
1. **Match Score**: the share of required skills that are on the resume
2. **Per-Skill Status**: Verified (also on GitHub) | On resume | Add to resume (GitHub only) | Missing
3. The ML output is shown for information only. It does not change the match score or the recruiter ranking

---

## Project Structure

```
resume-skill-gap-analyzer/
├── backend/
│   ├── main.py                      # FastAPI app and candidate analysis
│   ├── jobs_api.py                  # Recruiter jobs, applicants and export
│   ├── requirements.in              # Direct Python dependencies (edit this one)
│   ├── requirements.txt             # Exact versions, generated from requirements.in
│   ├── .env                         # API keys (gitignored)
│   ├── modules/
│   │   ├── auth.py                  # Password sign-in and report access
│   │   ├── job_store.py             # Private workspaces, jobs and applicants
│   │   ├── resume_match.py          # Skill matching with proof, and ranking
│   │   ├── resume_parser.py         # PDF/DOCX/TXT + skill extraction + aliases
│   │   ├── github_analyzer.py       # GitHub API deep analysis
│   │   ├── feature_engineering.py   # ML feature vectors
│   │   ├── ml_model.py             # LR + DT ensemble
│   │   ├── skill_gap_analyzer.py   # Gap computation
│   │   ├── report_generator.py     # Report compilation
│   │   ├── groq_llm.py            # Groq LLM integration
│   │   ├── database.py            # Candidates and analyses
│   │   └── sql.py                 # Postgres or SQLite connection
│   └── data/
│       ├── skills_master.json      # 300+ skills across 6 categories
│       ├── sample_job.json         # The demo job and its made-up applicants
│       ├── job_roles.json          # 20 job roles with requirements
│       ├── skill_aliases.json      # 150+ alias→canonical mappings
│       └── dataset_loader.py       # Training data for retraining the ML models
├── frontend/
│   ├── src/
│   │   ├── App.jsx                 # Picks the recruiter or candidate side
│   │   ├── recruiter/              # Jobs, applicants, resume upload
│   │   ├── CandidateApp.jsx        # Candidate side
│   │   ├── Results.jsx             # Analysis results + AI sections
│   │   ├── ErrorBoundary.jsx       # Error recovery component
│   │   └── ...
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
| `Alt+1-3` | Switch tabs (candidate side) |
| `Alt+N` | New analysis (candidate side) |
| `Alt+D` | Toggle dark mode |
| `Ctrl+Enter` | Submit form |
