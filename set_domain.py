#!/usr/bin/env python3
"""Switch canonical URLs, sitemap and robots to your custom domain.

Usage: python3 set_domain.py clipzy.in
Then commit + push to auto-deploy on Render.
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
WEB = ROOT / "web"
OLD = "https://clipzy-studio-bxp9.onrender.com"


def main():
    if len(sys.argv) != 2:
        print("Usage: python3 set_domain.py yourdomain.com")
        sys.exit(2)
    domain = sys.argv[1].strip().lower().removeprefix("https://").removeprefix("http://").strip("/")
    if not re.fullmatch(r"[a-z0-9-]+(\.[a-z0-9-]+)+", domain):
        print("Invalid domain:", domain)
        sys.exit(2)
    new = "https://" + domain
    changed = 0
    for f in list(WEB.glob("*.html")) + [WEB / "sitemap.xml", WEB / "robots.txt", ROOT / "README.md"]:
        if not f.is_file():
            continue
        txt = f.read_text(encoding="utf-8")
        out = txt.replace(OLD, new)
        if out != txt:
            f.write_text(out, encoding="utf-8")
            changed += 1
            print("updated", f.name)
    print(f"\nDone ({changed} files) → {new}")
    print("Next: Render → Settings → Custom Domains → add " + domain + " → point DNS → commit & push.")


if __name__ == "__main__":
    main()
