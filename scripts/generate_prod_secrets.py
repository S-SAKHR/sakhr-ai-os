#!/usr/bin/env python3
"""Generate ready-to-paste production secrets to stdout ONLY (never writes files)."""

from __future__ import annotations

import argparse
import base64
import getpass
import hashlib
import os
import secrets
import sys

from cryptography.fernet import Fernet


def _b64url(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def hash_pbkdf2(password: str, *, iterations: int = 210_000) -> str:
    """Hash password using the exact PBKDF2-HMAC-SHA256 format verified by core/auth.py."""
    salt = os.urandom(16)
    dk = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, iterations)
    return f"pbkdf2_sha256${iterations}${_b64url(salt)}${_b64url(dk)}"


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Generate SAKHR OS production secrets (stdout only; never writes to disk)."
    )
    parser.add_argument("--username", default="operator", help="Operator username (default: operator)")
    parser.add_argument("--password", default=None, help="Operator password (omit to prompt or --generate-password)")
    parser.add_argument(
        "--generate-password",
        action="store_true",
        help="Auto-generate a random initial operator password and print its hash.",
    )
    args = parser.parse_args()

    password = args.password
    generated_pw: str | None = None
    if password is None:
        if args.generate_password or not sys.stdin.isatty():
            generated_pw = secrets.token_urlsafe(20)
            password = generated_pw
        else:
            pw1 = getpass.getpass("Enter operator password: ")
            pw2 = getpass.getpass("Confirm operator password: ")
            if not pw1 or pw1 != pw2:
                print("Error: passwords must be non-empty and match.", file=sys.stderr)
                return 1
            password = pw1

    jwt_secret = secrets.token_hex(32)  # 64 hex chars (>= 32 high-entropy chars)
    bootstrap_secret = secrets.token_urlsafe(36)
    vault_key = Fernet.generate_key().decode("ascii")
    password_hash = hash_pbkdf2(password)

    print("# === SAKHR AI Creative OS Production Secrets (paste into Render / Cloud Secret Manager) ===")
    print("ENVIRONMENT=production")
    print("SAKHR_REQUIRE_AUTH=true")
    print(f"JWT_SECRET={jwt_secret}")
    print(f"AUTH_BOOTSTRAP_SECRET={bootstrap_secret}")
    print(f"YM_TOKEN_VAULT_KEY={vault_key}")
    print(f"OPERATOR_USERNAME={args.username}")
    print(f"OPERATOR_PASSWORD_HASH={password_hash}")
    if generated_pw is not None:
        print(f"# INITIAL_OPERATOR_PASSWORD (store safely in password manager, do NOT put in env): {generated_pw}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
