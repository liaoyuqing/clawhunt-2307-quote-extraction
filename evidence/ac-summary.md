# 5 期运行结论（由 scripts/make_evidence.py 生成）

| 期 | 段数 | 候选 | 入选 | 丢弃 | schema | AC2 占位符 | AC3 audience |
| --- | --- | --- | --- | --- | --- | --- | --- |
| ep01 | 26 | 16 | 8 | 8 | PASS | PASS（0 命中） | PASS（0 命中） |
| ep02 | 27 | 12 | 7 | 5 | PASS | PASS（0 命中） | PASS（0 命中） |
| ep03 | 25 | 14 | 10 | 4 | PASS | PASS（0 命中） | PASS（0 命中） |
| ep04 | 26 | 13 | 9 | 4 | PASS | PASS（0 命中） | PASS（0 命中） |
| ep05 | 26 | 12 | 9 | 3 | PASS | PASS（0 命中） | PASS（0 命中） |

丢弃原因分布（5 期合计）：

- amount: 6
- business_metric: 4
- cross_segment: 1
- placeholder: 5
- reason_too_long: 1
- rewrite: 1
- speaker_role_not_allowed: 5
- too_long: 1

合计丢弃 24 条候选；入选 43 条。
