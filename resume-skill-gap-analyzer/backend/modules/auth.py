"""
Access control.

- Recruiters sign in with RECRUITER_PASSWORD and get a signed token that expires.
- Candidates have no account. Each analysis comes back with its own signed token,
  so a candidate can reopen that one report and nothing else.
"""

import base64
import hashlib
import hmac
import json
import time
from typing import Optional

RECRUITER_TOKEN_TTL = 12 * 3600  # seconds


def _b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).decode().rstrip("=")


def _unb64(text: str) -> bytes:
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


class AuthService:
    def __init__(self, secret: str, recruiter_password: str = "") -> None:
        self._secret = secret.encode()
        self._password = recruiter_password

    @property
    def login_enabled(self) -> bool:
        return bool(self._password)

    def _sign(self, purpose: str, payload: str) -> str:
        message = f"{purpose}:{payload}".encode()
        return _b64(hmac.new(self._secret, message, hashlib.sha256).digest())

    def check_password(self, password: str) -> bool:
        if not self._password:
            return False
        return hmac.compare_digest(password.encode(), self._password.encode())

    # The password is part of the signed purpose, so changing it signs everyone out.
    @property
    def _recruiter_purpose(self) -> str:
        return f"recruiter:{self._password}"

    def issue_recruiter_token(self, now: Optional[float] = None) -> str:
        expires = int((now or time.time()) + RECRUITER_TOKEN_TTL)
        payload = _b64(json.dumps({"exp": expires}).encode())
        return f"{payload}.{self._sign(self._recruiter_purpose, payload)}"

    def is_recruiter(self, token: str) -> bool:
        if not self._password or token.count(".") != 1:
            return False
        payload, signature = token.split(".")
        expected = self._sign(self._recruiter_purpose, payload)
        if not hmac.compare_digest(signature.encode(), expected.encode()):
            return False
        try:
            return json.loads(_unb64(payload))["exp"] > time.time()
        except (ValueError, KeyError, TypeError):
            return False

    def analysis_token(self, analysis_id: int) -> str:
        return self._sign("analysis", str(analysis_id))

    def can_open_analysis(self, analysis_id: int, token: str) -> bool:
        return bool(token) and hmac.compare_digest(
            token.encode(), self.analysis_token(analysis_id).encode()
        )
