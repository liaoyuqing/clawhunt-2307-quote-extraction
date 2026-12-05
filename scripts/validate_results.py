"""对 results/*.json 做 JSON Schema 校验，并把逐期结论打到标准输出。

用法（工程根）：
    python scripts/validate_results.py

退出码：0 全部通过；1 有文件不通过或缺失。
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

from jsonschema import Draft202012Validator

ROOT = Path(__file__).resolve().parents[1]
EPISODES = ["ep01", "ep02", "ep03", "ep04", "ep05"]


def main() -> int:
    schema = json.loads((ROOT / "schema" / "quotes.schema.json").read_text(encoding="utf-8"))
    validator = Draft202012Validator(schema)
    failed = []
    print("schema: schema/quotes.schema.json (draft 2020-12)")
    print("episode | quotes | schema | errors")
    print("--------|--------|--------|-------")
    for ep in EPISODES:
        path = ROOT / "results" / f"{ep}.json"
        if not path.exists():
            print(f"{ep}    | MISSING")
            failed.append(ep)
            continue
        payload = json.loads(path.read_text(encoding="utf-8"))
        errors = sorted(validator.iter_errors(payload), key=lambda e: list(e.path))
        verdict = "PASS" if not errors else "FAIL"
        print(f"{ep}    | {len(payload['quotes']):6d} | {verdict:6s} | {len(errors)}")
        for err in errors:
            print(f"        -> {list(err.path)}: {err.message}")
        if errors:
            failed.append(ep)
    print()
    if failed:
        print("RESULT: FAIL -> " + ", ".join(failed))
        return 1
    print("RESULT: PASS")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
