#!/usr/bin/env python3
"""Post-deployment verification script for live cloud SAKHR OS endpoints."""

from __future__ import annotations

import argparse
import sys

import httpx


def _norm(url: str) -> str:
    return url.strip().rstrip("/")


def main() -> int:
    parser = argparse.ArgumentParser(description="Verify live cloud SAKHR OS deployment.")
    parser.add_argument("--studio-url", required=True, help="Live sakhr-sci-fi-studio HTTPS URL")
    parser.add_argument("--youtube-url", required=True, help="Live sakhr-youtube-manager HTTPS URL")
    parser.add_argument("--web-url", required=True, help="Live apps/web Vercel/Cloudflare Pages HTTPS URL")
    parser.add_argument("--username", default=None, help="Optional operator username to test /auth/login")
    parser.add_argument("--password", default=None, help="Optional operator password to test /auth/login")
    args = parser.parse_args()

    studio = _norm(args.studio_url)
    youtube = _norm(args.youtube_url)
    web = _norm(args.web_url)

    with httpx.Client(timeout=20.0, follow_redirects=True) as client:
        print(f"Checking health endpoints...")
        for name, base in (("studio", studio), ("youtube", youtube)):
            r = client.get(f"{base}/health")
            if r.status_code != 200:
                print(f"FAIL: {name} /health returned {r.status_code}", file=sys.stderr)
                return 1
            print(f"  OK: {name} /health -> {r.json()}")

        print("Checking CORS headers from web origin...")
        cors = client.options(
            f"{studio}/api/v1/system/capabilities",
            headers={"Origin": web, "Access-Control-Request-Method": "GET"},
        )
        allow_origin = cors.headers.get("access-control-allow-origin")
        print(f"  CORS allow-origin={allow_origin}")

        print("Checking production bootstrap 403 lockdown...")
        for name, base in (("studio", studio), ("youtube", youtube)):
            boot = client.post(
                f"{base}/api/v1/auth/bootstrap",
                json={"operator_id": "probe_check"},
            )
            if boot.status_code != 403:
                print(
                    f"FAIL: {name} /api/v1/auth/bootstrap returned {boot.status_code} (expected 403 in production)",
                    file=sys.stderr,
                )
                return 1
            print(f"  OK: {name} /api/v1/auth/bootstrap locked down (403)")

        print("Checking capabilities...")
        for name, base in (("studio", studio), ("youtube", youtube)):
            caps = client.get(f"{base}/api/v1/system/capabilities")
            if caps.status_code != 200:
                print(f"FAIL: {name} capabilities returned {caps.status_code}", file=sys.stderr)
                return 1
            print(f"  OK: {name} capabilities summary={caps.json().get('summary')}")

        if args.username and args.password:
            print("Checking credentialed login on both backends...")
            for name, base in (("studio", studio), ("youtube", youtube)):
                login = client.post(
                    f"{base}/api/v1/auth/login",
                    json={"username": args.username, "password": args.password},
                )
                if login.status_code != 200:
                    print(f"FAIL: {name} login returned {login.status_code}", file=sys.stderr)
                    return 1
                print(f"  OK: {name} login verified ({login.json().get('auth_mode')})")

        print("Checking Web OS frontend routes...")
        for route in ("/command-center", "/studio", "/youtube", "/agents", "/research", "/library", "/design-studio", "/settings"):
            page = client.get(f"{web}{route}")
            if page.status_code != 200:
                print(f"FAIL: {web}{route} returned {page.status_code}", file=sys.stderr)
                return 1
            print(f"  OK: {web}{route} -> 200")

    print("ALL LIVE DEPLOYMENT CHECKS PASSED!")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
