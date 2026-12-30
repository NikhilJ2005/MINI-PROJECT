# Resume Skill Gap Analyzer — Mini Project

SkillSync answers one question for small companies and placement cells: **"I got 50 resumes for one job. Who should I interview first, and why?"** It ranks resumes against a job and shows the resume line behind every skill. Candidates can check their own resume against a role too.

- Backend: FastAPI (Python) — resume parsing, GitHub analysis, ML models, report generation
- Frontend: Vite + React — create jobs, rank and shortlist applicants, check a resume
- Optional LLM features via Groq for enhanced extraction, coaching, and interview prep
- Docker + docker-compose for one-command local deployment

---

## Quick demo / TL;DR

- Open the site and click **Continue as Demo Recruiter**. There is no email or password.
- The sample job already has made-up applicants. Open one to see the proof behind their rank.
- Create your own job by pasting a job description, then drop in resumes (PDF, Word, text or ZIP).
- Compare people, shortlist them, get interview questions and download an Excel file.
- Or continue as a Demo Candidate to check one resume against a job description.
- Each visitor's data is private to their browser and deleted after 7 days.

---

## Key features

- Multi-format resume parsing (PDF, DOCX, TXT) using spaCy + regex + alias mapping
- Deep GitHub analysis (repos, languages, topics, dependencies, README parsing)
- 300+ skills master with alias/synonym resolution
- 20 job role templates with required/desired skills
- ML ensemble: Logistic Regression + Decision Tree for skill prediction & confidence
- Optional LLM (Groq) for advanced extraction, personalized coaching, and question generation
- Up to 50 resumes at a time, ranked with proof, with Excel export
- PDF of a candidate's own result
- Docker-ready, with a Railway setup

---

## Stack

- Languages: Python (backend), JavaScript/React (frontend), CSS
- Backend: FastAPI, Uvicorn
- Frontend: Vite + React
- ML / NLP: spaCy, scikit-learn (Logistic Regression + Decision Tree), trained on simulated candidate profiles
- Optional LLM: Groq (gpt-oss)
- Persistence: PostgreSQL when hosted, SQLite when running locally
- Deployment: Docker & docker-compose, Railway

---

## Repository layout

```
.
├── resume-skill-gap-analyzer/
│   ├── backend/
│   │   ├── main.py                  # FastAPI app (endpoints & business logic)
│   │   ├── requirements.txt
│   │   ├── modules/
│   │   │   ├── resume_parser.py
│   │   │   ├── github_analyzer.py
│   │   │   ├── feature_engineering.py
│   │   │   ├─�� ml_model.py
│   │   │   ├── skill_gap_analyzer.py
│   │   │   ├── report_generator.py
│   │   │   ├── groq_llm.py
│   │   │   └── database.py
│   │   └── data/
│   │       ├── skills_master.json
│   │       ├── job_roles.json
│   │       └── skill_aliases.json
│   ├── frontend/
│   │   ├── src/
│   │   │   ├── App.jsx
│   │   │   ├── Results.jsx
│   │   │   └── ...components
│   │   └── package.json
│   ├── Dockerfile
│   └── docker-compose.yml
├── sample_resumes/
└── README.md (this file)
```

---

## How it fits together

1. Frontend (Vite + React) has a recruiter side (jobs and applicants) and a candidate side (check one resume).
2. Frontend calls the FastAPI backend: /jobs for recruiters, /analyze for candidates.
3. Backend:
   - Parses resume text and extracts candidate claims (spaCy + regex + aliases)
   - Analyzes GitHub profile/repos for demonstrated skills
   - Featurizes inputs and runs ensemble ML models for per-skill probability
   - Computes gap analysis and generates reports
   - If GROQ_API_KEY is present, invokes LLM augmentation for coaching and interview prep
4. Results are returned to the frontend for visualization (ranked lists, proof, comparison).

---

## Quick Start — Local (Docker)

1. Clone:
```bash
git clone https://github.com/NikhilJ2005/MINI-PROJECT.git
cd MINI-PROJECT/resume-skill-gap-analyzer
```

2. Build & run:
```bash
# from resume-skill-gap-analyzer/
docker-compose up --build
```

3. Open:
- Backend: http://localhost:8000
- Frontend: http://localhost:5173

---

## Quick Start — Manual (dev)

Backend
```bash
cd resume-skill-gap-analyzer/backend
python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
python -m spacy download en_core_web_sm

cp .env.example .env
# optional: set GITHUB_TOKEN and GROQ_API_KEY

uvicorn main:app --reload --port 8000
```

Frontend
```bash
cd resume-skill-gap-analyzer/frontend
npm install
npm run dev
```

---

## Environment variables

The app runs without any of these. All settings are listed in `backend/.env.example`.

- GITHUB_TOKEN (optional) — GitHub API token increase rate limits for repo analysis
- GROQ_API_KEY (optional) — enable the AI features
- DATABASE_URL (needed on Railway) — Postgres address, so data survives a deploy. Without it, SQLite is used
- CORS_ORIGINS (optional) — extra allowed origins, comma-separated

---

## Notable API endpoints (backend)

- GET /health         — health check
- POST /analyze       — analyze uploaded resume file
- POST /analyze-text  — analyze raw resume text
- POST /demo/recruiter — open a private demo workspace
- /jobs and /jobs/{id} — jobs, applicants, decisions and Excel export
- GET /job-roles      — list supported job roles
- GET /skills-master  — list all skills


---

## ML & LLM notes

- Ensemble: Logistic Regression (calibrated) + Decision Tree (max depth 15) — used together for probabilities and explainability.
- The match score is the share of required skills on the resume. GitHub can verify a skill but never lowers the score.
- LLM features are optional and only enabled when GROQ_API_KEY is supplied; without it, the system uses deterministic parsing + ML.

---

## Development notes

- Resume parsing relies on spaCy and pattern-based extraction; add aliases to data/skill_aliases.json to improve detection.
- GitHub analysis uses REST calls — supply GITHUB_TOKEN to avoid low rate limits.
- Tests / sample resumes are in sample_resumes/ — use them for quick local checks.

---

## Deployments & hosting

- Railway: `railway.json` deploys frontend and backend as one service. See `resume-skill-gap-analyzer/README.md` for the settings and database it needs.
- Docker Compose: full local stack for development & testing.

---

## Contributing

Contributions welcome — please open issues for feature requests or bugs. Suggested workflow:
1. Fork the repo
2. Create a feature branch
3. Add tests where appropriate
4. Open a pull request with a clear description

Please add or update skill aliases and job role JSONs carefully — they directly affect model inputs and scoring.

---

## License & contact


- Author / Contact: NikhilJ2005 (GitHub) — open issues or PRs for questions.

---
