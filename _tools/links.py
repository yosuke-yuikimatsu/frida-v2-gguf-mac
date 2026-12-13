"""Check that every relative markdown link in the repo resolves: python -I _tools/links.py"""
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SKIP = {".git", ".mypy_cache", "__pycache__", "llama.cpp", ".venv", "frida_gguf.egg-info"}
LINK = re.compile(r"\[[^\]]*\]\(([^)\s#]+)(?:#[^)]*)?\)")

bad = []
for md in ROOT.rglob("*.md"):
    if SKIP & set(md.relative_to(ROOT).parts):
        continue
    for target in LINK.findall(md.read_text(encoding="utf-8-sig")):
        if "://" in target or target.startswith("mailto:") or "<" in target:
            continue
        if not (md.parent / target).exists():
            bad.append(f"{md.relative_to(ROOT)}: {target}")
print("\n".join(bad) or "OK")
sys.exit(1 if bad else 0)
