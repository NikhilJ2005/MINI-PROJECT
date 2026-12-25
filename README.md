# Resume Skill Gap Analyzer — Mini Project

AI-assisted resume & GitHub profile analyzer that detects skill gaps relative to target job roles, ranks candidates, and generates actionable coaching and learning plans.

- Backend: FastAPI (Python) — resume parsing, GitHub analysis, ML models, report generation
- Frontend: Vite + React — upload resumes, view results, compare candidates
- Optional LLM features via Groq for enhanced extraction, coaching, and interview prep
- Docker + docker-compose for one-command local deployment

---

## Quick demo / TL;DR

- Upload a resume (PDF/DOCX/TXT) and provide a GitHub username and target role → the app returns:
  - Detected skills and confidence scores
  - Per-skill status (Demonstrated / Claimed only / Missing)
  - Overall match & gap score vs the role
  - Suggested learning path and interview prep (LLM-powered if enabled)

---

## Key features

- Multi-format resume parsing (PDF, DOCX, TXT) using spaCy + regex + alias mapping
- Deep GitHub analysis (repos, languages, topics, dependencies, README parsing)
- 300+ skills master with alias/synonym resolution
- 20 job role templates with required/desired skills
- ML ensemble: Logistic Regression + Decision Tree for skill prediction & confidence
- Optional LLM (Groq) for advanced extraction, personalized coaching, and question generation
- Batch analysis, candidate comparison, PDF/CSV export
- Docker-ready, with a Railway setup

---

## Stack

- Languages: Python (backend), JavaScript/React (frontend), CSS
- Backend: FastAPI, Uvicorn
- Frontend: Vite + React
- ML / NLP: spaCy, scikit-learn (Logistic Regression + Decision Tree), HuggingFace dataset integration
- Optional LLM: Groq (gpt-oss)
- Persistence: SQLite (local)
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

1. Frontend (Vite + React) provides an upload form and UI to enter GitHub username and target role.
2. Frontend calls the FastAPI backend (/analyze, /analyze-text, /analyze-batch).
3. Backend:
   - Parses resume text and extracts candidate claims (spaCy + regex + aliases)
   - Analyzes GitHub profile/repos for demonstrated skills
   - Featurizes inputs and runs ensemble ML models for per-skill probability
   - Computes gap analysis and generates reports
   - If GROQ_API_KEY is present, invokes LLM augmentation for coaching and interview prep
4. Results are returned to the frontend for visualization (radar charts, tables, reports).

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
# set RECRUITER_PASSWORD, GITHUB_TOKEN and GROQ_API_KEY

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

The app runs without any of these, but recruiter features stay locked until you set a password. All settings are listed in `backend/.env.example`.

- RECRUITER_PASSWORD — unlocks batch analysis, candidates, rankings and the dashboard
- GITHUB_TOKEN (optional) — GitHub API token increase rate limits for repo analysis
- GROQ_API_KEY (optional) — enable the AI features
- CORS_ORIGINS (optional) — extra allowed origins, comma-separated

---

## Notable API endpoints (backend)

- GET /health         — health check
- POST /analyze       — analyze uploaded resume file
- POST /analyze-text  — analyze raw resume text
- POST /analyze-batch — analyze multiple resumes
- GET /job-roles      — list supported job roles
- GET /skills-master  — list all skills
- GET /candidates     — list candidates
- GET /dashboard      — analytics dashboard


---

## ML & LLM notes

- Ensemble: Logistic Regression (calibrated) + Decision Tree (max depth 15) — used together for probabilities and explainability.
- Skill gap scoring includes match percentage, per-skill status, and averaged confidence.
- LLM features are optional and only enabled when GROQ_API_KEY is supplied; without it, the system uses deterministic parsing + ML.

---

## Development notes

- Resume parsing relies on spaCy and pattern-based extraction; add aliases to data/skill_aliases.json to improve detection.
- GitHub analysis uses REST calls — supply GITHUB_TOKEN to avoid low rate limits.
- Tests / sample resumes are in sample_resumes/ — use them for quick local checks.

---

## Deployments & hosting

- Railway: `railway.json` deploys frontend and backend as one service. See `resume-skill-gap-analyzer/README.md` for the settings and volume it needs.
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
