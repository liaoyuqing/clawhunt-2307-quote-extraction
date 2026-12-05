"""生成 evidence/ 下的实测记录（UTF-8，不含本机路径）。

用法（工程根）：
    python scripts/make_evidence.py

脚本会真跑 pytest 与两个脚本，把输出写入 evidence/，并把本机绝对路径替换成 <project>。
"""
from __future__ import annotations

import json
import os
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
EVIDENCE = ROOT / "evidence"
EPISODES = ["ep01", "ep02", "ep03", "ep04", "ep05"]


def _clean(text: str) -> str:
    """去掉本机绝对路径，保证证据文件可以直接进仓库。"""
    out = text.replace(str(ROOT), "<project>").replace(str(ROOT).replace("\\", "/"), "<project>")
    out = re.sub(r"[A-Za-z]:\\\\[^\\s\"]+", "<local-path>", out)
    return out


def run(args: list[str]) -> tuple[int, str]:
    env = dict(os.environ)
    env["PYTHONIOENCODING"] = "utf-8"
    env["PYTHONWARNINGS"] = "ignore::DeprecationWarning"
    proc = subprocess.run(
        [sys.executable, *args],
        cwd=str(ROOT),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        env=env,
    )
    return proc.returncode, _clean((proc.stdout or "") + (proc.stderr or ""))


def write(name: str, content: str) -> Path:
    path = EVIDENCE / name
    path.write_text(content.rstrip() + "\n", encoding="utf-8")
    return path


def main() -> int:
    EVIDENCE.mkdir(exist_ok=True)
    summary = []

    code, out = run(["-m", "pytest", "-p", "no:cacheprovider"])
    write("pytest.log", out)
    last = [line for line in out.strip().splitlines() if line.strip()][-1]
    summary.append(("python -m pytest", code, last))

    code, out = run(["scripts/run_fixtures.py"])
    write("run-fixtures.log", out)
    passed = [line for line in out.strip().splitlines() if line.startswith("RESULT:")]
    summary.append(("python scripts/run_fixtures.py", code, passed[-1] if passed else "NO RESULT LINE"))

    code, out = run(["scripts/validate_results.py"])
    write("validate-results.log", out)
    passed = [line for line in out.strip().splitlines() if line.startswith("RESULT:")]
    summary.append(("python scripts/validate_results.py", code, passed[-1] if passed else "NO RESULT LINE"))

    ledger = json.loads((ROOT / "results" / "control-ledger.json").read_text(encoding="utf-8"))
    rows = ["# 5 期运行结论（由 scripts/make_evidence.py 生成）", ""]
    rows.append("| 期 | 段数 | 候选 | 入选 | 丢弃 | schema | AC2 掩码标记 | AC3 audience |")
    rows.append("| --- | --- | --- | --- | --- | --- | --- | --- |")
    for row in ledger["episodes"]:
        rows.append(
            f"| {row['episode_id']} | {row['segments']} | {row['candidates']} | {row['kept']} | "
            f"{row['dropped']} | {'PASS' if row['schema_valid'] else 'FAIL'} | "
            f"{'PASS' if row['ac2'] else 'FAIL'}（{row['mask_token_hits']} 命中） | "
            f"{'PASS' if row['ac3'] else 'FAIL'}（{row['audience_hits']} 命中） |"
        )
    rows.append("")
    agg: dict = {}
    for row in ledger["episodes"]:
        for reason, n in row["drop_reasons"].items():
            agg[reason] = agg.get(reason, 0) + n
    rows.append("丢弃原因分布（5 期合计）：")
    rows.append("")
    for reason, n in sorted(agg.items()):
        rows.append(f"- {reason}: {n}")
    rows.append("")
    rows.append(f"合计丢弃 {sum(agg.values())} 条候选；入选 {sum(r['kept'] for r in ledger['episodes'])} 条。")
    write("ac-summary.md", "\n".join(rows))

    cmd_lines = ["# 实测命令与退出码", ""]
    for cmd, code, tail in summary:
        cmd_lines.append(f"- `{cmd}` -> 退出码 {code}，末行：`{tail}`")
    write("commands.log", "\n".join(cmd_lines))

    for cmd, code, tail in summary:
        print(f"{cmd} -> EXIT={code} | {tail}")
    return 0 if all(code == 0 for _, code, _ in summary) else 1


if __name__ == "__main__":
    raise SystemExit(main())
