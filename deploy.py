"""One-command deploy: push this folder to GitHub and create a free Render web service.

Usage:
    GITHUB_TOKEN=ghp_... RENDER_API_KEY=rnd_... python3 deploy.py
Optional:
    GITHUB_USER=... RENDER_OWNER_ID=... RENDER_REGION=singapore
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parent
REPO_NAME = "clipzy-studio"


def req(url: str, token: str, method: str = "GET", data: dict | None = None, accept: str = "application/vnd.github+json"):
    body = json.dumps(data).encode() if data is not None else None
    r = Request(url, data=body, method=method, headers={
        "Authorization": "Bearer " + token,
        "Accept": accept,
        "Content-Type": "application/json",
        "User-Agent": "clipzy-deploy",
    })
    try:
        with urlopen(r, timeout=60) as resp:
            return json.load(resp)
    except Exception as e:
        detail = ""
        if hasattr(e, "read"):
            try:
                detail = e.read().decode()[:400]
            except Exception:
                pass
        raise RuntimeError(f"{method} {url}: {e} {detail}") from e


def git(*args: str, env: dict | None = None) -> str:
    p = subprocess.run(["git", *args], cwd=ROOT, capture_output=True, text=True, env=env)
    if p.returncode:
        raise RuntimeError("git " + " ".join(args) + ":\n" + (p.stderr or p.stdout)[-600:])
    return p.stdout.strip()


def main():
    gh = os.environ.get("GITHUB_TOKEN", "").strip()
    rn = os.environ.get("RENDER_API_KEY", "").strip()
    if not gh or not rn:
        print("Missing GITHUB_TOKEN or RENDER_API_KEY", file=sys.stderr)
        sys.exit(2)

    # 1. GitHub user + public repo
    me = req("https://api.github.com/user", gh)
    user = os.environ.get("GITHUB_USER") or me["login"]
    try:
        repo = req("https://api.github.com/repos/" + user + "/" + REPO_NAME, gh)
        print("Using existing GitHub repo:", repo["html_url"])
    except RuntimeError:
        repo = req("https://api.github.com/user/repos", gh, "POST", {
            "name": REPO_NAME, "public": True, "description": "Clipzy Studio - free online AI video clip maker",
            "auto_init": False,
        })
        print("Created GitHub repo:", repo["html_url"])

    # 2. Push source (models/ and local data are gitignored)
    if not (ROOT / ".git").exists():
        git("init", "-b", "main")
    git("config", "user.email", "deploy@clipzy.local")
    git("config", "user.name", "Clipzy Deploy")
    git("add", "-A")
    if subprocess.run(["git", "diff", "--cached", "--quiet"], cwd=ROOT).returncode:
        git("commit", "-m", "Clipzy Studio - real video clip maker")
    remote = f"https://x-access-token:{gh}@github.com/{user}/{REPO_NAME}.git"
    out = git("remote", "get-url", "origin") if subprocess.run(
        ["git", "remote", "get-url", "origin"], cwd=ROOT, capture_output=True).returncode == 0 else ""
    if out:
        git("remote", "set-url", "origin", remote)
    else:
        git("remote", "add", "origin", remote)
    print("Pushing to GitHub...")
    git("push", "--force", "origin", "main")
    # Remove token from remote URL after push
    git("remote", "set-url", "origin", f"https://github.com/{user}/{REPO_NAME}.git")

    # 3. Render free web service
    owner = os.environ.get("RENDER_OWNER_ID")
    if not owner:
        owners = req("https://api.render.com/v1/owners?limit=20", rn, accept="application/json")
        # Render returns {"data": [{"owner": {"id": ...}}]} or a list
        items = owners.get("data", owners) if isinstance(owners, dict) else owners
        if not items:
            raise RuntimeError("No Render owners found for this API key")
        owner = items[0].get("owner", items[0])["id"]
    region = os.environ.get("RENDER_REGION", "singapore")
    svc = req("https://api.render.com/v1/services", rn, "POST", {
        "type": "web_service",
        "name": REPO_NAME,
        "ownerId": owner,
        "repo": f"https://github.com/{user}/{REPO_NAME}",
        "branch": "main",
        "autoDeployTrigger": "commit",
        "envVars": [
            {"key": "PORT", "value": "10000"},
            {"key": "HOST", "value": "0.0.0.0"},
            {"key": "CLIPZY_DATA", "value": "/tmp/clipzy-studio-data"},
            {"key": "CLIPZY_WHISPER_THREADS", "value": "2"},
        ],
        "serviceDetails": {
            "runtime": "docker",
            "plan": "free",
            "region": region,
            "healthCheckPath": "/api/health",
            "envSpecificDetails": {
                "dockerfilePath": "./Dockerfile",
                "dockerContext": ".",
            },
        },
    }, accept="application/json")
    details = svc.get("service", svc).get("serviceDetails", {})
    print("\n=== LIVE ===")
    print("URL:", details.get("url"))
    print("Dashboard:", svc.get("service", svc).get("dashboardUrl"))
    print("Deploy ID:", svc.get("deployId"))


if __name__ == "__main__":
    main()
