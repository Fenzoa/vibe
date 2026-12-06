"""Check every Guardian passage word for word against its Project Gutenberg text.

Usage: python tools/verify_passages.py [cache_dir]
Needs network on first run; texts are cached in cache_dir (default /tmp/vibe-gutenberg).
"""
import json
import re
import sys
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
cache = Path(sys.argv[1] if len(sys.argv) > 1 else "/tmp/vibe-gutenberg")
cache.mkdir(parents=True, exist_ok=True)


def norm(s: str) -> str:
    s = s.replace("_", "")  # Gutenberg italics
    s = s.translate(str.maketrans({"’": "'", "‘": "'", "“": '"', "”": '"'}))
    return re.sub(r"\s+", " ", s)


def text(n: int) -> str:
    f = cache / f"pg{n}.txt"
    if not f.exists():
        url = f"https://www.gutenberg.org/cache/epub/{n}/pg{n}.txt"
        req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 (text fetch)"})
        f.write_bytes(urllib.request.urlopen(req, timeout=60).read())
    return norm(f.read_text(encoding="utf-8", errors="replace"))


bad = 0
for p in json.loads((ROOT / "vibe" / "data" / "passages.json").read_text()):
    ok = norm(p["text"]) in text(p["gutenberg"])
    bad += not ok
    print(("OK   " if ok else "FAIL ") + f'{p["book"]} ({p["where"]})')
sys.exit(1 if bad else 0)
