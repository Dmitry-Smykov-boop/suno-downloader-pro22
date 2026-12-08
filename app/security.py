import os, secrets
from passlib.context import CryptContext
from itsdangerous import URLSafeTimedSerializer, BadSignature, SignatureExpired
pwd = CryptContext(schemes=["bcrypt"], deprecated="auto")
serializer = URLSafeTimedSerializer(os.getenv("SECRET_KEY", "unsafe-development-secret"))
def hash_password(password: str) -> str: return pwd.hash(password)
def verify_password(password: str, hashed: str) -> bool: return pwd.verify(password, hashed)
def new_password() -> str: return secrets.token_urlsafe(15)
def make_session(user_id: int) -> str: return serializer.dumps({"uid": user_id})
def read_session(token: str):
    try: return serializer.loads(token, max_age=60*60*24*7).get("uid")
    except (BadSignature, SignatureExpired): return None
def make_reset_token(email: str) -> str: return serializer.dumps({"reset": email}, salt="password-reset")
def read_reset_token(token: str):
    try: return serializer.loads(token, salt="password-reset", max_age=1800).get("reset")
    except (BadSignature, SignatureExpired): return None
