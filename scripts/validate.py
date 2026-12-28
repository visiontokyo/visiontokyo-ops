#!/usr/bin/env python3
import ast
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
errors = 0
for path in sorted(ROOT.rglob("*")):
    if not path.is_file() or any(p in {".git", "__pycache__", ".venv", "node_modules"} for p in path.relative_to(ROOT).parts):
        continue
    try:
        if path.suffix == ".py":
            ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        elif path.suffix == ".json":
            json.loads(path.read_text(encoding="utf-8"))
    except (SyntaxError, ValueError, UnicodeDecodeError):
        errors += 1
        print(f"構文エラー: {path.relative_to(ROOT)}")
print(f"構文エラー数: {errors}")
sys.exit(1 if errors else 0)
