# SkillSync

**"I got 50 resumes for one job. Who should I interview first, and why?"**

SkillSync ranks resumes for a job and shows the resume line behind every skill. It is made for small companies and college placement cells that sort resumes by hand. Candidates can use the same check on their own resume before they apply.

**[Try the live demo](https://mini-project-production-9823.up.railway.app)**: one click, no email or password.

![A job with ranked applicants and the proof behind each skill](docs/images/job.png)

## What it does

**For recruiters**
- Paste a job description. The app suggests the skills, and you choose the must-haves
- Drop in up to 50 resumes at once: PDF, Word, text, scans and photos, or a ZIP
- See who shows which skill, with the line from their resume
- Get suggestions for skills described in other words, and count them with one click
- Compare 2 or 3 people side by side
- Shortlist people, add notes and get interview questions based on each resume
- Download everything as an Excel file

**For candidates**
- Paste a job description and see what your resume is missing, and what to fix first
- Get AI tips, practice questions and a learning plan
- Download the result as a PDF

![Three people compared, skill by skill](docs/images/compare.png)

## How ranking works

1. How many **must-haves** the resume shows
2. How many of those appear in a **job or project**, not only in a skills list
3. How many **nice-to-haves** it shows

There is no hidden score, and the same resume always gets the same result. AI writes tips and questions, but it never ranks anyone, adds a skill or changes a result.

It can miss a skill, and it can't tell whether a claim is true, so a person always decides.

## Skills described in other words

"Automated our builds and releases" never says CI/CD, so plain matching misses it. A small embedding model (all-MiniLM-L6-v2, running inside the app) compares the meaning of each resume line with short descriptions of 36 skills, and suggests lines that may fit. A suggestion **never counts until a recruiter confirms it**.

Tested on 70 resume lines kept aside until the end, where every line is checked against every skill:

| Method | Skills found (of 49) | Suggestions that were right |
|--------|------|------|
| Plain matching | 0 | none made |
| Word overlap (TF-IDF) | 24 | 11% |
| **Embedding model** | **22** | **81%** |

The settings were chosen on a separate set of 40 lines. All the lines were written for this project to avoid the usual words, so real resumes may give different results, and plain matching scores 0 here by design. The lines are in `evaluation/lines.py`, and `python -m evaluation.run` repeats the test. An automatic check fails if the published numbers stop being true.

## Privacy

- Each visitor gets a private workspace, opened by a random token that only their browser holds
- Uploads are deleted after 7 days, or at once with a button
- Emails, links and phone numbers are removed before any text goes to the AI service

## Tech

| Part | Built with |
|------|-----------|
| Frontend | React 19, Vite |
| Backend | Python 3.11, FastAPI |
| Database | PostgreSQL when hosted, SQLite on a laptop |
| Reading files | PyMuPDF, python-docx, Tesseract, spaCy |
| Finding reworded skills | all-MiniLM-L6-v2 with ONNX Runtime |
| Tips and questions (optional) | Groq (gpt-oss) |
| Hosting | Docker on Railway |

```
resume-skill-gap-analyzer/
├── backend/
│   ├── main.py             startup, security headers, serving the site
│   ├── jobs_api.py         recruiters: jobs, applicants, questions, Excel
│   ├── candidate_api.py    candidates: check one resume
│   ├── pdf_report.py       the candidate's PDF
│   ├── fetch_model.py      downloads the embedding model
│   ├── evaluation/         labelled lines and the test for it
│   ├── modules/
│   │   ├── resume_parser.py   file → text and contact details
│   │   ├── ocr.py             scans and photos → text
│   │   ├── resume_match.py    text → skills, proof and rank
│   │   ├── meaning.py         skills described in other words
│   │   ├── interview.py       proof → interview questions
│   │   ├── job_store.py       private workspaces
│   │   ├── sql.py             Postgres or SQLite
│   │   └── ...
│   └── tests/
└── frontend/src/
    ├── recruiter/          jobs, applicants, compare, uploads
    ├── candidate/          the resume check
    └── HowItWorks.jsx
docs/PRESENTATION_GUIDE.md  demo script and likely questions
```

## Run it on your computer

You need Python 3.11 and Node 22. No accounts or keys are required.

```bash
cd resume-skill-gap-analyzer/backend
pip install -r requirements.txt
python -m spacy download en_core_web_sm
python fetch_model.py
uvicorn main:app --reload --port 8000
```

In a second terminal:

```bash
cd resume-skill-gap-analyzer/frontend
cp .env.example .env
npm install
npm run dev
```

Then open http://localhost:5173. To read scans too, install Tesseract's English data (`tesseract-ocr-eng` on Ubuntu) and set `TESSDATA_PREFIX` if it is in an unusual place.

Or run everything with Docker from `resume-skill-gap-analyzer/` with `docker compose up --build`.

## Host it on Railway

1. **New Project → Deploy from GitHub repo**, and pick this repo. `railway.json` does the rest.
2. Add a PostgreSQL database in the same project **and the same region**. In the app's **Variables**, add `DATABASE_URL` = `${{Postgres.DATABASE_URL}}`.
3. Optional: add `GROQ_API_KEY` and `GITHUB_TOKEN`.
4. Open `/config` on your site. It should say `"storage": "postgres"` and `"meaning_search": true`. If it says `"temporary file"`, step 2 is missing and every deploy deletes the data.

| Variable | Needed? | What it does |
|----------|---------|--------------|
| `DATABASE_URL` | When hosted | Postgres address. Without it, a SQLite file is used |
| `GROQ_API_KEY` | Optional | AI tips and questions |
| `GITHUB_TOKEN` | Optional | Raises GitHub's limit from 60 to 5,000 requests an hour. Needs no permissions |
| `GROQ_MODELS` | Optional | Groq models to use, best first |
| `SERPER_API_KEY` | Optional | Checked links in the learning plan |
| `CORS_ORIGINS` | Optional | Only if the frontend is on another address |

## Tests

```bash
cd resume-skill-gap-analyzer/backend
python -m pytest tests
```

Set `TEST_DATABASE_URL` to run the same tests on Postgres. Every pull request runs both, and also builds the site and the Docker image.

The API is described at `/docs` on a running site.
