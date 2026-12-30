"""
Access to a candidate's own report.

Candidates have no account. Each check comes back with a signed token, which opens
that one report and nothing else. Recruiter workspaces are in job_store.py.
"""

import base64
import hashlib
import hmac


class ReportTokens:
    def __init__(self, secret: str) -> None:
        self._secret = secret.encode()

    def create(self, analysis_id: int) -> str:
        digest = hmac.new(self._secret, f"analysis:{analysis_id}".encode(), hashlib.sha256).digest()
        return base64.urlsafe_b64encode(digest).decode().rstrip("=")

    def is_valid(self, analysis_id: int, token: str) -> bool:
        return hmac.compare_digest(token.encode(), self.create(analysis_id).encode())
