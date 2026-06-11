"""
auth.py
-------
Password hashing + JWT issuing/verification. Written defensively so the rest of
the app still imports cleanly even if the optional crypto libs aren't installed
yet (handy in a fresh prototype env). In a real deployment, install the full
requirements and set REQUEST_SECRET.

NOTE: this is server-side code only. It never asks anyone to type a password
into a field here — login is performed by the client against /auth/login.
"""
import os
import datetime as dt

SECRET = os.getenv("REQUEST_SECRET", "dev-secret-change-me")
ALGORITHM = "HS256"
TOKEN_TTL_HOURS = 12

# ---- password hashing (passlib if available, else a clearly-labelled dev fallback) ----
try:
    from passlib.context import CryptContext
    _pwd = CryptContext(schemes=["bcrypt"], deprecated="auto")

    def hash_password(p: str) -> str:
        return _pwd.hash(p)

    def verify_password(p: str, h: str) -> bool:
        return _pwd.verify(p, h)
except Exception:  # pragma: no cover - fallback for bare envs
    import hashlib

    def hash_password(p: str) -> str:
        return "sha256$" + hashlib.sha256(p.encode()).hexdigest()

    def verify_password(p: str, h: str) -> bool:
        return hash_password(p) == h


# ---- JWT (python-jose if available) ----
try:
    from jose import jwt, JWTError

    def create_token(user_id: int, role: str) -> str:
        payload = {
            "sub": str(user_id),
            "role": role,
            "exp": dt.datetime.now(dt.timezone.utc) + dt.timedelta(hours=TOKEN_TTL_HOURS),
        }
        return jwt.encode(payload, SECRET, algorithm=ALGORITHM)

    def decode_token(token: str) -> dict | None:
        try:
            return jwt.decode(token, SECRET, algorithms=[ALGORITHM])
        except JWTError:
            return None
except Exception:  # pragma: no cover
    import base64, json, hmac, hashlib

    def create_token(user_id: int, role: str) -> str:
        body = base64.urlsafe_b64encode(
            json.dumps({"sub": str(user_id), "role": role}).encode()
        ).decode()
        sig = hmac.new(SECRET.encode(), body.encode(), hashlib.sha256).hexdigest()[:16]
        return f"{body}.{sig}"

    def decode_token(token: str) -> dict | None:
        try:
            body, sig = token.split(".")
            expect = hmac.new(SECRET.encode(), body.encode(), hashlib.sha256).hexdigest()[:16]
            if sig != expect:
                return None
            return json.loads(base64.urlsafe_b64decode(body.encode()))
        except Exception:
            return None
