"""
Storage for demo workspaces: jobs, applicants, and the recruiter's decisions.

Each visitor gets a private workspace, opened with a random token that only their
browser holds. Workspaces are deleted for good after WORKSPACE_DAYS.
"""

import hashlib
import json
import secrets
import time
from typing import Dict, List, Optional, Tuple

from modules.database import Database
from modules.resume_match import keep_confirmed

WORKSPACE_DAYS = 7
MAX_JOBS = 10
MAX_APPLICANTS = 100
MAX_STORAGE_BYTES = 400 * 1024 * 1024

_CONTACT_FIELDS = ("name", "email", "phone", "education", "linkedin_url", "github_url")
_APPLICANT_COLUMNS = (*_CONTACT_FIELDS, "filename", "resume_text", "match", "scanned")
_INSERT_APPLICANT = (
    f"INSERT INTO applicants (job_id, {', '.join(_APPLICANT_COLUMNS)}, created_at) "
    f"VALUES ({', '.join('?' * (len(_APPLICANT_COLUMNS) + 2))})"
)
_SUMMARY_COLUMNS = ("id", *_CONTACT_FIELDS, "filename", "scanned", "match", "status", "notes", "questions", "created_at")


class LimitReached(Exception):
    """The message is safe to show to the visitor."""


class JobStore:
    def __init__(self, db: Database) -> None:
        self._connect, self._single = db._connect, db._single
        with self._connect() as conn:
            if conn.is_postgres:
                conn.execute("SELECT pg_advisory_xact_lock(7205759)")
            conn.script("""
                CREATE TABLE IF NOT EXISTS workspaces (
                    id TEXT PRIMARY KEY,
                    expires_at DOUBLE PRECISION NOT NULL
                );
                CREATE TABLE IF NOT EXISTS jobs (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    workspace_id TEXT NOT NULL REFERENCES workspaces(id) ON DELETE CASCADE,
                    title TEXT NOT NULL,
                    description TEXT NOT NULL,
                    skills TEXT NOT NULL,
                    is_sample INTEGER NOT NULL DEFAULT 0,
                    created_at DOUBLE PRECISION NOT NULL
                );
                CREATE TABLE IF NOT EXISTS applicants (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    job_id INTEGER NOT NULL REFERENCES jobs(id) ON DELETE CASCADE,
                    name TEXT NOT NULL,
                    email TEXT NOT NULL,
                    phone TEXT NOT NULL,
                    education TEXT NOT NULL,
                    linkedin_url TEXT NOT NULL,
                    github_url TEXT NOT NULL,
                    filename TEXT NOT NULL,
                    resume_text TEXT NOT NULL,
                    match TEXT NOT NULL,
                    status TEXT NOT NULL DEFAULT 'new',
                    notes TEXT NOT NULL DEFAULT '',
                    created_at DOUBLE PRECISION NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_jobs_workspace ON jobs(workspace_id);
                CREATE INDEX IF NOT EXISTS idx_applicants_job ON applicants(job_id);
            """)
            conn.add_column("applicants", "questions", "TEXT NOT NULL DEFAULT ''")
            conn.add_column("applicants", "scanned", "INTEGER NOT NULL DEFAULT 0")

    # ----------------------------------------------------------- workspaces
    @staticmethod
    def _workspace_id(token: str) -> str:
        # Only the hash is stored, so a copy of the database opens nothing.
        return hashlib.sha256(token.encode()).hexdigest()

    @staticmethod
    def _storage_used(conn) -> int:
        if conn.is_postgres:
            return conn.execute(
                "SELECT COALESCE(SUM(pg_column_size(resume_text) + pg_column_size(match)), 0) AS used FROM applicants"
            ).fetchone()["used"]
        page, total, free = (
            conn.execute(f"PRAGMA {name}").fetchone()[name]
            for name in ("page_size", "page_count", "freelist_count")
        )
        return page * (total - free)

    def create_workspace(self, sample: Dict) -> Tuple[str, float]:
        """Open a workspace with a sample job in it. Returns (token, expires_at)."""
        token = secrets.token_urlsafe(32)
        workspace_id = self._workspace_id(token)
        expires_at = time.time() + WORKSPACE_DAYS * 86400
        with self._connect() as conn:
            if self._storage_used(conn) > MAX_STORAGE_BYTES:
                raise LimitReached("The demo is full right now. Please try again tomorrow.")
            conn.execute("INSERT INTO workspaces VALUES (?, ?)", (workspace_id, expires_at))
            job_id = self._insert_job(
                conn, workspace_id, sample["title"], sample["description"], sample["skills"], True)
            conn.insert_many(_INSERT_APPLICANT, [
                (job_id, *self._applicant_values(*person), time.time()) for person in sample["people"]])
        return token, expires_at

    def open_workspace(self, token: str) -> Optional[Dict]:
        with self._single() as conn:
            row = conn.execute(
                "SELECT id, expires_at FROM workspaces WHERE id = ? AND expires_at > ?",
                (self._workspace_id(token), time.time()),
            ).fetchone()
            return dict(row) if row else None

    def delete_workspace(self, workspace_id: str) -> None:
        with self._single() as conn:
            conn.execute("DELETE FROM workspaces WHERE id = ?", (workspace_id,))

    def delete_expired(self) -> int:
        with self._single() as conn:
            return conn.execute(
                "DELETE FROM workspaces WHERE expires_at <= ?", (time.time(),)
            ).rowcount

    # ----------------------------------------------------------------- jobs
    @staticmethod
    def _job(row) -> Dict:
        job = dict(row)
        job["skills"] = json.loads(job["skills"])
        job["is_sample"] = bool(job["is_sample"])
        return job

    @staticmethod
    def _insert_job(conn, workspace_id, title, description, skills, is_sample) -> int:
        return conn.insert("""
            INSERT INTO jobs (workspace_id, title, description, skills, is_sample, created_at)
            VALUES (?, ?, ?, ?, ?, ?)
        """, (workspace_id, title, description, json.dumps(skills), int(is_sample), time.time()))

    def create_job(self, workspace_id: str, title: str, description: str, skills: List[Dict]) -> int:
        with self._connect() as conn:
            conn.lock("workspaces", workspace_id)
            count = conn.execute(
                "SELECT COUNT(*) AS n FROM jobs WHERE workspace_id = ?", (workspace_id,)
            ).fetchone()["n"]
            if count >= MAX_JOBS:
                raise LimitReached(f"The demo allows {MAX_JOBS} jobs. Delete one to add another.")
            return self._insert_job(conn, workspace_id, title, description, skills, False)

    def list_jobs(self, workspace_id: str) -> List[Dict]:
        with self._single() as conn:
            rows = conn.execute("""
                SELECT j.id, j.title, j.skills, j.is_sample, j.created_at,
                       COUNT(a.id) AS applicant_count,
                       COUNT(a.id) FILTER (WHERE a.status = 'shortlist') AS shortlisted_count,
                       COUNT(a.id) FILTER (WHERE a.status = 'new') AS new_count
                FROM jobs j LEFT JOIN applicants a ON a.job_id = j.id
                WHERE j.workspace_id = ? GROUP BY j.id ORDER BY j.id DESC
            """, (workspace_id,)).fetchall()
            return [self._job(r) for r in rows]

    def get_job(self, token: str, job_id: int) -> Optional[Dict]:
        """The job, if this token's workspace is still open and owns it."""
        with self._single() as conn:
            row = conn.execute("""
                SELECT j.id, j.title, j.description, j.skills, j.is_sample, j.created_at
                FROM jobs j JOIN workspaces w ON w.id = j.workspace_id
                WHERE j.id = ? AND w.id = ? AND w.expires_at > ?
            """, (job_id, self._workspace_id(token), time.time())).fetchone()
            return self._job(row) if row else None

    def update_job(self, job_id: int, title: str, description: str, skills: List[Dict], match) -> None:
        """Save the job and check every resume again. `match` is called with a resume's text."""
        with self._connect() as conn:
            conn.lock("jobs", job_id)
            conn.execute(
                "UPDATE jobs SET title = ?, description = ?, skills = ? WHERE id = ?",
                (title, description, json.dumps(skills), job_id),
            )
            for row in conn.execute(
                "SELECT id, resume_text, match FROM applicants WHERE job_id = ?", (job_id,)
            ).fetchall():
                conn.execute("UPDATE applicants SET match = ?, questions = '' WHERE id = ?",
                             (json.dumps(keep_confirmed(json.loads(row["match"]), match(row["resume_text"]))), row["id"]))

    def delete_job(self, job_id: int) -> None:
        with self._single() as conn:
            conn.execute("DELETE FROM jobs WHERE id = ?", (job_id,))

    # ----------------------------------------------------------- applicants
    @staticmethod
    def _applicant(row) -> Dict:
        applicant = dict(row)
        applicant["match"] = json.loads(applicant["match"])
        applicant["scanned"] = bool(applicant["scanned"])
        applicant["questions"] = json.loads(applicant["questions"] or "null")
        return applicant

    @staticmethod
    def _applicant_values(info: Dict, filename: str, text: str, match: Dict, scanned=False) -> List:
        return [info.get(f) or "" for f in _CONTACT_FIELDS] + [
            filename, text, json.dumps(match), int(scanned)]

    def save_applicant(
        self, job_id: int, info: Dict, filename: str, text: str, match: Dict, scanned=False,
    ) -> Tuple[int, bool]:
        """
        Add an applicant. Returns (id, updated).

        A newer resume from the same person (same name and email, or the very same
        text) replaces the old one and keeps the recruiter's decision and notes. Interview
        questions were about the old resume, so they are cleared.
        """
        values = self._applicant_values(info, filename, text, match, scanned)
        with self._connect() as conn:
            conn.lock("jobs", job_id)
            existing = conn.execute("""
                SELECT id, match FROM applicants WHERE job_id = ? AND (
                    resume_text = ? OR (email != '' AND lower(email) = lower(?) AND lower(name) = lower(?))
                )
            """, (job_id, text, info.get("email") or "", info.get("name") or "")).fetchone()
            if existing:
                match = keep_confirmed(json.loads(existing["match"]), match)
                values = self._applicant_values(info, filename, text, match, scanned)
                conn.execute(
                    f"UPDATE applicants SET {', '.join(f'{c} = ?' for c in _APPLICANT_COLUMNS)}, questions = '' WHERE id = ?",
                    (*values, existing["id"]),
                )
                return existing["id"], True
            count = conn.execute(
                "SELECT COUNT(*) AS n FROM applicants WHERE job_id = ?", (job_id,)
            ).fetchone()["n"]
            if count >= MAX_APPLICANTS:
                raise LimitReached(f"The demo allows {MAX_APPLICANTS} resumes for each job.")
            return conn.insert(_INSERT_APPLICANT, (job_id, *values, time.time())), False

    def list_applicants(self, job_id: int) -> List[Dict]:
        """Everyone who applied, without the full resume text."""
        with self._single() as conn:
            rows = conn.execute(
                f"SELECT {', '.join(_SUMMARY_COLUMNS)} FROM applicants WHERE job_id = ?", (job_id,)
            ).fetchall()
            return [self._applicant(r) for r in rows]

    def get_applicant(self, job_id: int, applicant_id: int) -> Optional[Dict]:
        with self._single() as conn:
            row = conn.execute(
                f"SELECT {', '.join(_SUMMARY_COLUMNS)} FROM applicants WHERE id = ? AND job_id = ?",
                (applicant_id, job_id),
            ).fetchone()
            return self._applicant(row) if row else None

    def change_match(self, job_id: int, applicant_id: int, change) -> Optional[Dict]:
        """Replace an applicant's match with change(match). Returns it, or None if there was nothing to change."""
        with self._connect() as conn:
            conn.lock("jobs", job_id)
            row = conn.execute(
                "SELECT match FROM applicants WHERE id = ? AND job_id = ?", (applicant_id, job_id)).fetchone()
            match = change(json.loads(row["match"])) if row else None
            if match:
                conn.execute("UPDATE applicants SET match = ?, questions = '' WHERE id = ?",
                             (json.dumps(match), applicant_id))
            return match

    def save_questions(self, job_id: int, applicant_id: int, questions: Dict) -> None:
        with self._single() as conn:
            conn.execute("UPDATE applicants SET questions = ? WHERE id = ? AND job_id = ?",
                         (json.dumps(questions), applicant_id, job_id))

    def get_resume_text(self, job_id: int, applicant_id: int) -> Optional[str]:
        with self._single() as conn:
            row = conn.execute(
                "SELECT resume_text FROM applicants WHERE id = ? AND job_id = ?", (applicant_id, job_id)
            ).fetchone()
            return row["resume_text"] if row else None

    def update_applicant(self, job_id: int, applicant_id: int, changes: Dict) -> bool:
        """Change the decision ('status') or 'notes'."""
        fields = [f for f in ("status", "notes") if f in changes]
        with self._single() as conn:
            return conn.execute(
                f"UPDATE applicants SET {', '.join(f'{f} = ?' for f in fields)} WHERE id = ? AND job_id = ?",
                (*(changes[f] for f in fields), applicant_id, job_id),
            ).rowcount > 0

    def delete_applicant(self, job_id: int, applicant_id: int) -> bool:
        with self._single() as conn:
            return conn.execute(
                "DELETE FROM applicants WHERE id = ? AND job_id = ?", (applicant_id, job_id)
            ).rowcount > 0
