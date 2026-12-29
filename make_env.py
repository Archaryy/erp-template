"""Writes .env for Docker, with a fresh secret key and database password. Needs nothing but Python.

    python make_env.py                    to try it on this computer, at http://localhost:8000
    python make_env.py erp.example.com    for a server with a domain, with HTTPS

Add --demo for a public demo: no passwords, and ALL DATA IS WIPED EVERY NIGHT.
"""
import re
import secrets
import sys
from pathlib import Path

ENV = Path(__file__).resolve().parent / ".env"


def content(domain="", demo=False):
    lines = [
        "# Made by make_env.py. Secret: never commit or share this file, and keep a copy somewhere safe.",
        f"DJANGO_SECRET_KEY={secrets.token_urlsafe(60)}",
        f"POSTGRES_PASSWORD={secrets.token_hex(24)}",
        "DJANGO_TIME_ZONE=UTC",
    ]
    if domain:
        lines += [f"DOMAIN={domain}", f"DJANGO_ALLOWED_HOSTS={domain}", "DJANGO_HTTPS=1", "DJANGO_BEHIND_PROXY=1"]
    else:
        lines += ["DJANGO_ALLOWED_HOSTS=localhost,127.0.0.1", "DJANGO_HTTPS=0", "DJANGO_BEHIND_PROXY=0"]
    if demo:
        lines.append("DJANGO_DEMO=1")
    profiles = [name for name, wanted in (("https", domain), ("demo", demo)) if wanted]
    if profiles:
        lines.append(f"COMPOSE_PROFILES={','.join(profiles)}")
    return "\n".join(lines) + "\n"


def main(arguments, env=ENV):
    demo = "--demo" in arguments
    rest = [text for text in arguments if text != "--demo"]
    domain = rest[0].strip().lower() if rest else ""
    if domain and not re.fullmatch(r"[a-z0-9-]+(\.[a-z0-9-]+)+", domain):
        return f"'{domain}' is not a domain. Write it like erp.example.com, without https://."
    try:
        # "x": never overwrite. The database keeps its first password, so a new one would lock the app out.
        with env.open("x", encoding="utf-8", newline="\n") as file:
            file.write(content(domain, demo))
    except FileExistsError:
        return ".env is already there, so nothing changed. To change the domain, edit it by hand and keep the passwords."
    print(".env written. Now run: docker compose up -d --build")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
