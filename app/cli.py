import argparse, os, secrets
from getpass import getpass
from email_validator import validate_email, EmailNotValidError
from app.database import SessionLocal
from app.models import User
from app.security import hash_password, new_password
def main():
    parser = argparse.ArgumentParser()
    sub = parser.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("create-admin"); p.add_argument("--email", required=True)
    args = parser.parse_args()
    try: email = validate_email(args.email, check_deliverability=False).normalized
    except EmailNotValidError as e: raise SystemExit(str(e))
    token = os.getenv("ADMIN_BOOTSTRAP_TOKEN", "")
    if not token or token.startswith("CHANGE-ME"): raise SystemExit("Set a strong ADMIN_BOOTSTRAP_TOKEN in .env first.")
    supplied = getpass("ADMIN_BOOTSTRAP_TOKEN: ")
    if not secrets.compare_digest(token, supplied): raise SystemExit("Invalid bootstrap token.")
    password = new_password()
    with SessionLocal() as db:
        if db.query(User).filter_by(email=email).first(): raise SystemExit("User already exists.")
        db.add(User(email=email, password_hash=hash_password(password), is_admin=True))
        db.commit()
    print(f"Admin: {email}\nTemporary password (save it now): {password}")
if __name__ == "__main__": main()
