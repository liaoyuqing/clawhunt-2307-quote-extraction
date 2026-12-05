"""跑 5 期虚构转写稿：输出结果 JSON、控制台账，并做 AC2/AC3 自动检查。

用法（在工程根执行）：
    python scripts/run_fixtures.py

退出码：0 全部通过；1 有硬性失败（条数越界、掩码标记/audience 入选、schema 不过）。
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app.ip.quotes.extractor import StubModelClient, extract, load_transcript  # noqa: E402
from app.ip.quotes.validators import MAX_QUOTES, MIN_QUOTES, MASK_TOKEN_PATTERN  # noqa: E402

EPISODES = ["ep01", "ep02", "ep03", "ep04", "ep05"]


def load_schema() -> dict:
    return json.loads((ROOT / "schema" / "quotes.schema.json").read_text(encoding="utf-8"))


def schema_errors(payload: dict, schema: dict) -> list:
    from jsonschema import Draft202012Validator

    return sorted(Draft202012Validator(schema).iter_errors(payload), key=lambda e: list(e.path))


def main() -> int:
    schema = load_schema()
    results_dir = ROOT / "results"
    results_dir.mkdir(exist_ok=True)

    fixtures = {}
    for ep in EPISODES:
        fixtures[ep] = (ROOT / "data" / "model_outputs" / f"{ep}.json").read_text(encoding="utf-8")
    client = StubModelClient(fixtures)

    ledger = []
    failures = []
    print("episode | segments | candidates | kept | dropped | schema | AC2 | AC3")
    print("--------|----------|------------|------|---------|--------|-----|----")

    for ep in EPISODES:
        transcript = load_transcript(ROOT / "data" / "transcripts" / f"{ep}.json")
        result = extract(transcript, client)
        payload = result.draft.to_payload()
        (results_dir / f"{ep}.json").write_text(
            json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )
        (results_dir / f"{ep}-l1-draft.json").write_text(
            json.dumps(result.draft.review_task(), ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )

        errs = schema_errors(payload, schema)
        # AC2：掩码标记句子没有入选
        mask_token_hits = [q for q in payload["quotes"] if MASK_TOKEN_PATTERN.search(q["text"])]
        # AC3：audience 句子没有入选（角色字段 + 原文真实角色双重检查）
        by_seq = {seg.seq: seg for seg in transcript.segments}
        audience_hits = [
            q for q in payload["quotes"]
            if q["speaker_role"] == "audience" or by_seq[q["seq"]].speaker_role == "audience"
        ]
        # 逐字引用二次校验：text 必须是原文子串
        deletes = []
        from app.ip.quotes.fillers import canonical

        for q in payload["quotes"]:
            if canonical(q["text"]) not in canonical(by_seq[q["seq"]].text):
                deletes.append(q["seq"])

        ac1 = MIN_QUOTES <= len(payload["quotes"]) <= MAX_QUOTES and not errs
        ac2 = not mask_token_hits
        ac3 = not audience_hits
        ac_quote = not deletes

        ledger.append(
            {
                "episode_id": ep,
                "segments": transcript.segment_count,
                "candidates": result.candidates,
                "kept": len(payload["quotes"]),
                "dropped": len(result.dropped),
                "drop_reasons": _counts(result.dropped),
                "schema_valid": not errs,
                "schema_errors": [e.message for e in errs],
                "mask_token_hits": len(mask_token_hits),
                "audience_hits": len(audience_hits),
                "verbatim_violations": deletes,
                "ac1": ac1,
                "ac2": ac2,
                "ac3": ac3,
            }
        )

        print(
            f"{ep}    | {transcript.segment_count:8d} | {result.candidates:10d} | "
            f"{len(payload['quotes']):4d} | {len(result.dropped):7d} | "
            f"{'PASS' if not errs else 'FAIL':6s} | {'PASS' if ac2 else 'FAIL'} | {'PASS' if ac3 else 'FAIL'}"
        )
        if not (ac1 and ac2 and ac3 and ac_quote):
            failures.append(ep)

    (results_dir / "control-ledger.json").write_text(
        json.dumps({"episodes": ledger, "prompt_version": "ip.quotes.v1"}, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )

    print()
    print("丢弃原因分布（全部 5 期合计）:")
    agg = {}
    for row in ledger:
        for reason, n in row["drop_reasons"].items():
            agg[reason] = agg.get(reason, 0) + n
    for reason, n in sorted(agg.items()):
        print(f"  {reason:28s} {n}")
    print(f"  合计丢弃 {sum(agg.values())} 条")

    print()
    print("AC2 掩码标记自动检查: " + ("PASS（0 命中）" if all(r["ac2"] for r in ledger) else "FAIL"))
    print("AC3 audience 自动检查: " + ("PASS（0 命中）" if all(r["ac3"] for r in ledger) else "FAIL"))

    if failures:
        print()
        print("RESULT: FAIL -> " + ", ".join(failures))
        return 1
    print()
    print("RESULT: PASS")
    return 0


def _counts(dropped) -> dict:
    counts: dict = {}
    for item in dropped:
        counts[item.reason] = counts.get(item.reason, 0) + 1
    return dict(sorted(counts.items()))


if __name__ == "__main__":
    raise SystemExit(main())
