"""
Opens the database and stores candidates' resume checks.

Uses Postgres when DATABASE_URL is set, otherwise a SQLite file. See modules/sql.py.
Recruiter workspaces are in job_store.py.
"""

import json
import os
import time
from typing import Dict, Optional

from loguru import logger

from modules.sql import Postgres, Sqlite

_LOCAL_DATA_DIR = os.path.join(os.path.dirname(os.path.dirname(__file__)), "data")
_CANDIDATE_FIELDS = (
    "name", "email", "phone", "education", "github_username", "github_url", "linkedin_url",
    "resume_text", "resume_filename",
)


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
        self._create_tables()
        logger.info(f"[Database] Ready, using {self.storage}")

    def close(self) -> None:
        self._engine.close()

    def _create_tables(self) -> None:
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
                    candidate_id INTEGER NOT NULL REFERENCES candidates(id) ON DELETE CASCADE,
                    target_role TEXT NOT NULL,
                    match_score DOUBLE PRECISION DEFAULT 0,
                    gap_score DOUBLE PRECISION DEFAULT 0,
                    confidence DOUBLE PRECISION DEFAULT 0,
                    composite_score DOUBLE PRECISION DEFAULT 0,
                    report_json TEXT DEFAULT '{}',
                    github_skills TEXT DEFAULT '[]',
                    missing_skills TEXT DEFAULT '[]',
                    analyzed_at DOUBLE PRECISION NOT NULL
                );
                CREATE TABLE IF NOT EXISTS app_settings (
                    key TEXT PRIMARY KEY,
                    value TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_analyses_candidate ON analyses(candidate_id);
            """)
            # Added after the first release.
            conn.add_column("analyses", "composite_score", "DOUBLE PRECISION DEFAULT 0")

    def get_or_create_setting(self, key: str, default: str) -> str:
        """Return the stored value, saving `default` first if there is none."""
        with self._connect() as conn:
            conn.execute(
                "INSERT INTO app_settings (key, value) VALUES (?, ?) ON CONFLICT (key) DO NOTHING",
                (key, default),
            )
            return conn.execute("SELECT value FROM app_settings WHERE key = ?", (key,)).fetchone()["value"]

    def insert_candidate(self, candidate: Dict) -> int:
        columns = (*_CANDIDATE_FIELDS, "extracted_skills", "created_at")
        with self._connect() as conn:
            return conn.insert(
                f"INSERT INTO candidates ({', '.join(columns)}) VALUES ({', '.join('?' * len(columns))})",
                (*(candidate.get(f) or "" for f in _CANDIDATE_FIELDS),
                 json.dumps(candidate.get("extracted_skills", [])), time.time()),
            )

    def delete_candidate(self, candidate_id: int) -> None:
        """Delete a resume and every check made from it."""
        with self._single() as conn:
            conn.execute("DELETE FROM candidates WHERE id = ?", (candidate_id,))

    def delete_candidates_before(self, cutoff: float) -> int:
        with self._single() as conn:
            return conn.execute("DELETE FROM candidates WHERE created_at < ?", (cutoff,)).rowcount

    def insert_analysis(self, analysis: Dict) -> int:
        with self._connect() as conn:
            return conn.insert("""
                INSERT INTO analyses
                    (candidate_id, target_role, match_score, gap_score, confidence, composite_score,
                     report_json, github_skills, missing_skills, analyzed_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """, (
                analysis["candidate_id"], analysis["target_role"],
                *(analysis.get(f, 0) for f in ("match_score", "gap_score", "confidence", "composite_score")),
                json.dumps(analysis.get("report", {})),
                json.dumps(analysis.get("github_skills", [])),
                json.dumps(analysis.get("missing_skills", [])),
                time.time(),
            ))

    def get_analysis(self, analysis_id: int) -> Optional[Dict]:
        with self._single() as conn:
            row = conn.execute(
                "SELECT id, candidate_id, target_role, report_json FROM analyses WHERE id = ?", (analysis_id,)
            ).fetchone()
            return {**row, "report_json": json.loads(row["report_json"] or "{}")} if row else None
