# SkillSync: Presentation Guide

## 1. The idea in one line

**"I got 50 resumes for one job. Who should I interview first, and why?"**

SkillSync ranks resumes against a job and shows the resume line behind every skill.

**Who it is for:** small companies and college placement cells that sort resumes by hand and don't have hiring software.

## 2. A three-minute demo

1. Open the site and click **Continue as Demo Recruiter**. Point out that it asks for no email or password.
2. Open **Backend Developer (sample)**. It has 8 made-up applicants, already ranked.
3. Open **Karan** (rank 2) and show the resume lines that prove each skill.
4. Compare **Rohit** (rank 3). Rohit lists every must-have too, but only in a skills list. Karan used them at work, so Karan ranks higher. *This is the best moment of the demo.*
5. Tick **Compare** on Karan and Rohit and click **Compare 2 people** to show the difference side by side.
6. Click **Shortlist** on Karan, open the details and click **Get interview questions**. They come from Karan's own resume.
7. Click **Download shortlist** and open the Excel file. It has the ranking, the proof and the questions.
8. Go back, click **New job**, paste a real job description and click **Find skills**. Then drop in a ZIP of resumes.
9. If there is time, click **Switch**, choose the candidate side and click **Try it with a sample**.

Everything except the candidate's AI tips and practice questions works without Groq, so a bad connection can't break the demo. If Groq is down, the interview questions are put together from the resume instead, and the page says so.

## 3. How ranking works

People are ordered by:

1. How many must-haves their resume shows
2. How many of those appear in a job or project, not only in a skills list
3. How many nice-to-haves it shows

People with equal results share a rank.

**How one resume is read** (`modules/resume_match.py`)
- Split the text into lines, and join sentences that the PDF broke in two
- Use headings to tell work and projects apart from skills lists
- Look for each skill and its other names, such as "k8s" for Kubernetes
- Accept clear proof through a related skill: Django proves Python, and the page says "through Django"
- Ignore links, and lines such as "eager to learn Docker"

## 4. Tech stack

| Part | Choice | Why |
|------|--------|-----|
| Backend | Python, FastAPI | Good libraries for reading PDFs and for ML |
| Frontend | React 19, Vite | Two sides, recruiter and candidate, loaded separately |
| Database | PostgreSQL (SQLite on a laptop) | Data survives every deploy, and many people can write at once |
| Reading files | PyMuPDF, python-docx, Tesseract, spaCy | PDF text, Word text, scans and photos, finding names |
| ML | scikit-learn: Logistic Regression and Decision Tree | Used on the candidate side only |
| AI | Groq (gpt-oss), optional | Resume tips, interview questions, learning path |
| Hosting | Docker on Railway | Frontend and backend as one service |

## 5. The candidate side

A candidate adds a resume and pastes a job description (or picks a role). The page shows how many must-haves the resume covers, what to fix first, and the proof for each skill. **It is the same check the recruiter sees.**

Pipeline: read resume → match skills → check GitHub → ML models → AI tips → report.

- **Match score** = the share of required skills on the resume
- **GitHub** can mark a skill as verified. It never lowers a score, because most work code is private
- **ML models** (35% Logistic Regression, 65% Decision Tree, 13 features) run as a study. They don't change any result. The **How it works** page explains them
- **AI** writes tips, practice questions and a learning plan. The three requests run at the same time to save waiting

## 6. Privacy and safety

- Demo sign-in collects no personal details
- Emails, links and phone numbers are removed before any text goes to the AI. For interview questions, it only sees the matching resume lines
- Each visitor gets a private workspace, opened by a random token only their browser holds. The database stores only a hash of it
- Uploads are deleted after 7 days, or at once with **Delete everything now**
- Scans are read in a separate process that can't see any passwords or keys, and is stopped if it takes too long
- Limits on file size, number of jobs and number of requests
- Names and notes are written to Excel as text, so they can't run as formulas

## 7. Questions you may get

**Why not use AI to rank people?**
A recruiter has to be able to explain a decision. Here, every result points to a line in the resume, and the same resume always gets the same result.

**Isn't this just keyword search?**
It is text matching, but it also checks *where* a skill appears. Someone who used Docker in a job ranks above someone who only listed it.

**What was the ML trained on?**
Simulated candidate profiles, not real resumes. Real labelled hiring data is private and hard to get. A script can add public resume data, but the saved models don't use any.

**Where is AI used, and what if it is wrong?**
Only for writing: tips, practice questions, interview questions, and suggesting skills from a job description, which the recruiter then checks. It never ranks anyone or adds a skill to a resume.

**What does the 98% model accuracy mean?**
The training labels came from hand-written rules, so it shows how well the models learned those rules. It does *not* mean 98% accuracy at predicting good hires. Say this before anyone asks.

**What can it get wrong?**
It can miss a skill written in an unusual way, it can misread a blurry scan (those are marked), and it can't tell whether a claim is true. That is why it shows proof and never rejects anyone by itself.

**Does it reject people automatically?**
No. It only orders them. A person makes every decision.

**What would a real company need next?**
Real accounts, more languages than English, and a fairness check on real hiring data.

## 8. Main API endpoints

| Endpoint | Purpose |
|----------|---------|
| `POST /demo/recruiter` | Open a private workspace with the sample job |
| `POST /jobs/suggest-skills` | Suggest skills from a job description |
| `GET, POST /jobs` | List or create jobs |
| `GET, PUT, DELETE /jobs/{id}` | Ranked applicants, edit and re-rank, delete |
| `POST /jobs/{id}/applicants` | Add one resume |
| `PATCH /jobs/{id}/applicants/{id}` | Save a decision or notes |
| `POST /jobs/{id}/applicants/{id}/questions` | Interview questions |
| `GET /jobs/{id}/export` | Excel file |
| `DELETE /workspace` | Delete everything |
| `POST /analyze` | Candidate analysis of one resume |
| `GET /export/pdf/{id}` | Candidate report as PDF |
