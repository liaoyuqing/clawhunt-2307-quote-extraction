# 金句候选抽取 · 提示词与逐字引用约束（ip.quotes.v1）

个人 IP 内容助手的第一个 AI 辅助工具：从**已脱敏**的访谈转写稿里挑出可直接做短视频文案的原话候选，
输出为 L1 草稿，进入人工复核队列，**不得直接对外发送**。

本仓库只做「提示词 + 调用代码 + 校验层 + 样例数据」，不依赖数据库、不调用任何公网模型服务。

## 1. 依赖与运行环境

- Python 3.11+（实测 3.11.9）
- 运行期依赖：`fastapi`、`uvicorn`、`pydantic`（仅为可选的 HTTP 挂载点）
- 校验与测试：`jsonschema`（draft 2020-12）、`pytest`、`httpx`（TestClient 传递依赖）
- 不使用任何第三方模型 SDK；真实客户端的 HTTP 调用只用标准库 `urllib`

安装：

```bash
python -m pip install -r requirements.txt
```

## 2. 目录结构

```text
prompts/ip_quotes_v1.md            提示词（版本号 + 输出契约 + 3 条虚构 few-shot + 禁止项）
schema/quotes.schema.json          输出 JSON Schema（draft 2020-12，5–10 条）
app/ip/sanitize.py                 统一脱敏入口（调用前门禁）
app/ip/quotes/models.py            数据结构：Segment / Transcript / 候选 / 丢弃项
app/ip/quotes/fillers.py           口语填充词归一化（逐字引用比较用）
app/ip/quotes/validators.py        校验层（本单核心）
app/ip/quotes/extractor.py         调用层：ModelClient 协议 + 离线桩 + 真实客户端 + L1 草稿
app/main.py                        可选 FastAPI 挂载点
data/transcripts/ep01..ep05.json   5 期虚构转写稿（每期 25–27 段）
data/model_outputs/ep01..ep05.json 离线桩的预置模型输出（含故意违规的陷阱候选）
results/ep01..ep05.json            5 期实际运行结果（quotes[]，Schema 校验对象）
results/ep01..ep05-l1-draft.json   L1 草稿队列任务体（stage/requires_human_review/sendable + 丢弃摘要）
results/control-ledger.json        控制台账（条数、丢弃原因分布、逐条 AC 结论）
scripts/run_fixtures.py            跑 5 期 + 写结果 + 台账 + AC2/AC3 自动检查
scripts/validate_results.py        对 results/*.json 做 JSON Schema 校验
tests/                             单测与端到端用例
evidence/                          实测输出（pytest 末行、运行结论、schema 校验）
```

## 3. 跑法与预期输出

全部测试：

```bash
python -m pytest
```

预期末行（实测）：

```text
74 passed（耗时随机器不同，末行以 evidence/pytest.log 为准）
```

跑 5 期样例并做 AC 自动检查：

```bash
python scripts/run_fixtures.py
```

预期输出（实测，节选）：

```text
episode | segments | candidates | kept | dropped | schema | AC2 | AC3
ep01    |       26 |         16 |    8 |       8 | PASS   | PASS | PASS
ep02    |       27 |         12 |    7 |       5 | PASS   | PASS | PASS
ep03    |       25 |         14 |   10 |       4 | PASS   | PASS | PASS
ep04    |       26 |         13 |    9 |       4 | PASS   | PASS | PASS
ep05    |       26 |         12 |    9 |       3 | PASS   | PASS | PASS
RESULT: PASS
```

结果文件单独做 Schema 校验：

```bash
python scripts/validate_results.py
```

可选 HTTP 挂载点（无模型端点时返回 503，不会回退到公网服务）：

```bash
python -m uvicorn app.main:app
```

## 4. 校验层做了什么

候选进入 `quotes[]` 前必须依次通过（`app/ip/quotes/validators.py`）：

1. `seq` 存在于本期转写稿；
2. `speaker_role` ∈ {host, guest}，**且与原文该段角色一致**（把 audience 改标成 guest 也会被拦）；
3. 文本不含脱敏掩码标记 `[PHONE_1]` 这类 `[A-Z_]+_数字`；
4. 文本不含金额（`800元`、`3.5万元`、`￥800`、`八十万元`）与经营数字（`三倍`、`四成`、`30%`）；
5. `theme` ∈ {观点, 经历, 方法, 反思}；
6. **逐字引用**：去掉口语填充词后，必须是同一 `seq` 原文的子串；
7. 长度 12–40 字符（去空白、含标点）；
8. `reason` 非空且 ≤ 30 字符；
9. 同段、同句去重；
10. 超过 10 条时丢弃尾部；少于 5 条时**抛 `InsufficientQuotesError` 判定本次失败**，绝不凑数。

不合规候选一律**丢弃**（不截断、不改写），并在返回里给 `dropped[]` 与稳定原因码：
`empty_text` / `seq_invalid` / `seq_not_found` / `speaker_role_not_allowed` / `mask token` /
`amount` / `business_metric` / `theme_not_in_enum` / `cross_segment` / `rewrite` /
`too_short` / `too_long` / `reason_missing` / `reason_too_long` / `duplicate` / `duplicate_seq` / `over_limit`。

## 5. 换成真实模型客户端

调用层只依赖一个协议：

```python
class ModelClient(Protocol):
    name: str
    def complete(self, prompt: str) -> str: ...
```

替换步骤：

1. 设置三个环境变量（缺一不可，缺任一则 `LocalModelClient.from_env()` 返回 `None`，接口回 503）：
   `IP_QUOTES_LLM_ENDPOINT`、`IP_QUOTES_LLM_API_KEY`、`IP_QUOTES_LLM_MODEL`。
2. endpoint 必须指向**境内自建或私有部署**的推理服务。
3. 若要接入客户已有的统一模型网关，实现一个 `complete(prompt) -> str` 的类，
   在装配处（`app/main.py` 的 `build_client`）换成它即可；校验层与提示词无需改动。

**硬约束**：不得把转写稿发送到境外服务，也不引入任何向境外发送数据的第三方 SDK；
本仓库因此不提供任何默认公网地址。

## 6. 脱敏入口对接点

`app/ip/sanitize.py` 是唯一的门禁：

- 输入的转写稿必须带 `sanitizer_version: "ip.sanitize.v1"`，否则 `UnsanitizedTranscriptError`；
- 兜底扫描原始手机号 / 邮箱 / 身份证形态的字符串，命中即拒绝，避免把裸数据送进模型；
- 手机号判定不依赖单一写法：先剥掉分隔符与 `+86` 前缀，再用裸号与 `138****0000` 掩码两条正则判定，
  因此 `13800138000`、`138-0000-0000`、`138 0000 0000`、`138****0000`、`+86 138-0000-0000` 都会被拦下；
- 判定顺序固定为「脱敏版本标记 → 裸手机号（含分隔符/掩码/+86）→ 邮箱 → 身份证」，
  任何一步命中即抛异常终止调用，**不降级放行**；
- 掩码标记 `[PHONE_1]` 不算裸号，交给候选校验层按 `mask_token` 处理。

上游脱敏工单完成后，只需保证它产出的转写稿带上同一个 `sanitizer_version` 字段；
本模块不实现脱敏算法本身，只在调用前做版本校验与兜底检查。

## 7. L1 草稿与人工复核

`extract()` 返回的 `AIReviewDraft` 固定带三个标记：`stage="L1"`、`requires_human_review=True`、`sendable=False`。
`review_task()` 产出的是复核队列任务体（`queue="content_review"`），包含候选、丢弃摘要与提示词版本号；
**本仓库没有任何对外发送的代码路径**，员工在复核队列里挑选后由内容工作流发布。

## 8. 版本管理

- 提示词首行就是版本号：`version: ip.quotes.v1`；`load_prompt()` 会校验首行，版本不符直接报错。
- 改提示词必须同步升版本号（`ip.quotes.v2`…），并同步 `PROMPT_VERSION`、Schema 的 `version.const`、
  结果文件名与台账里的 `prompt_version`；不要原地改 v1，否则历史结果无法复现。
- 每次运行结果都带 `version` 字段，便于回溯是哪一版提示词产出的。

## 9. 验收项对照

| 验收项 | 实现 | 用例 / 脚本 |
| --- | --- | --- |
| 5 期每期 5–10 条且通过 Schema | `validators.py` 条数边界 + `schema/quotes.schema.json` | `tests/test_fixtures_ac.py::test_each_episode_returns_5_to_10_schema_valid`、`scripts/validate_results.py` |
| 含掩码标记句子不入选 | `validators.py` 的 `MASK_TOKEN_PATTERN` 拦截 | `tests/test_validators.py::test_mask_token_candidate_is_dropped`、`test_no_mask_token_quote` |
| audience 不入选 | 角色枚举 + 与原文角色比对 | `tests/test_validators.py::test_audience_candidate_is_dropped`、`test_no_audience_quote` |
| 提示词含版本号与 3 条 few-shot | `prompts/ip_quotes_v1.md` | `tests/test_extractor.py::test_prompt_has_version_and_three_few_shots` |
| 未脱敏（含分隔符/掩码/+86 手机号）转写稿拒绝调用 | `app/ip/sanitize.py` 的 `_has_phone` + `assert_sanitized` | `tests/test_sanitize.py`（14 条，含 plain/hyphen/space/masked/cc 五种写法） |

## 10. 已知限制

- 5 期转写稿与模型输出全部虚构，只用于验证规则是否生效；真实模型输出分布不同，
  首次接入建议对 20–30 期真实（已脱敏）稿件做一次人工比对，校准 `reason` 质量。
- 填充词表是保守白名单（`嗯/呃/那个/对/就是说` 等），未覆盖方言语气词；
  遇到新口癖需要补 `fillers.py` 的 `LEAD_FILLERS`/`TAIL_FILLERS`。
- 金额与经营数字用正则拦截，覆盖常见中文/阿拉伯数字写法，但不做语义理解；
  个别隐晦表述（如「一台车的钱」）需要人工复核兜底。
- 不实现转写、脱敏、发布，也不做数据库落库：本单无依赖，全部按接口桩先行。
