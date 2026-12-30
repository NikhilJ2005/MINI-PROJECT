# SkillSync: Presentation Guide

## 1. The idea in one line

**"I got 50 resumes for one job. Who should I interview first, and why?"**

SkillSync ranks resumes against a job and shows the resume line behind every skill.

**Who it is for:** small companies and college placement cells that sort resumes by hand and don't have hiring software.

## 2. A two-minute demo

1. Open the site and click **Continue as Demo Recruiter**. Point out that it asks for no email or password.
2. Open **Backend Developer (sample)**. It has 8 made-up applicants, already ranked.
3. Open **Karan** (rank 2) and show the resume lines that prove each skill.
4. Compare **Rohit** (rank 3). Rohit lists every must-have too, but only in a skills list. Karan used them at work, so Karan ranks higher. *This is the best moment of the demo.*
5. Click **Shortlist** on two people, then **Download shortlist** and open the Excel file. The second sheet has the proof.
6. Go back, click **New job**, paste a real job description and click **Find skills**.
7. Drop in a ZIP of resumes and let the audience watch the progress bar.

This works without any AI service, so a bad connection to Groq can't break the demo.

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
| Reading files | PyMuPDF, python-docx, spaCy | PDF text, Word text, finding names |
| ML | scikit-learn: Logistic Regression and Decision Tree | Used on the candidate side only |
| AI | Groq (gpt-oss), optional | Resume tips, interview questions, learning path |
| Hosting | Docker on Railway | Frontend and backend as one service |

## 5. The candidate side

A candidate uploads one resume, picks a role or pastes a job description, and sees what is missing.

Pipeline: read resume → check GitHub → build features → ML models → gap analysis → report.

- **Match score** = the share of required skills on the resume
- **GitHub** can mark a skill as verified. It never lowers a score, because most work code is private
- **ML models** (35% Logistic Regression, 65% Decision Tree, 13 features) are shown for information. They don't change the score

## 6. Privacy and safety

- Demo sign-in collects no personal details
- Each visitor gets a private workspace, opened by a random token only their browser holds. The database stores only a hash of it
- Uploads are deleted after 7 days, or at once with **Delete everything now**
- Limits on file size, number of jobs and number of requests
- Names and notes are written to Excel as text, so they can't run as formulas

## 7. Questions you may get

**Why not use AI to rank people?**
A recruiter has to be able to explain a decision. Here, every result points to a line in the resume, and the same resume always gets the same result.

**Isn't this just keyword search?**
It is text matching, but it also checks *where* a skill appears. Someone who used Docker in a job ranks above someone who only listed it.

**What was the ML trained on?**
Simulated candidate profiles, not real resumes. Real labelled hiring data is private and hard to get. A script can add public resume data, but the saved models don't use any.

**What does the 98% model accuracy mean?**
The training labels came from hand-written rules, so it shows how well the models learned those rules. It does *not* mean 98% accuracy at predicting good hires. Say this before anyone asks.

**What can it get wrong?**
It can miss a skill written in an unusual way, it can't read scanned images, and it can't tell whether a claim is true. That is why it shows proof and never rejects anyone by itself.

**Does it reject people automatically?**
No. It only orders them. A person makes every decision.

**What would a real company need next?**
Real accounts, reading scanned resumes, and a fairness check on real hiring data.

## 8. Main API endpoints

| Endpoint | Purpose |
|----------|---------|
| `POST /demo/recruiter` | Open a private workspace with the sample job |
| `POST /jobs/suggest-skills` | Suggest skills from a job description |
| `GET, POST /jobs` | List or create jobs |
| `GET, PUT, DELETE /jobs/{id}` | Ranked applicants, edit and re-rank, delete |
| `POST /jobs/{id}/applicants` | Add one resume |
| `PATCH /jobs/{id}/applicants/{id}` | Save a decision or notes |
| `GET /jobs/{id}/export` | Excel file |
| `DELETE /workspace` | Delete everything |
| `POST /analyze` | Candidate analysis of one resume |
| `GET /export/pdf/{id}` | Candidate report as PDF |
