# Platform V9 开发说明

配套学习：[v9-learning-guide.md](v9-learning-guide.md)  
总览：[platform-architecture-guide.md](platform-architecture-guide.md)

代码以当前仓库为准。V9 在 V6 Evaluation Engine、V2 安全风控和 V8 质量门禁之上，补上 **AI 专项安全评测**：固定红队场景、确定性安全评估器、真实执行证据、安全发现闭环和发布门禁。不新增微服务，不重写 Agent Harness、RAG、权限系统或评测引擎。

所有主动测试只针对本项目授权的隔离测试环境、合成数据和测试身份。不建设无限制自主攻击 Agent，不访问第三方目标。

## 1. V9 解决的问题

V6 已有 `SecurityEvaluator`，V2 已有风险规则，V8 已有 `max_security_hard_fails`。但仍缺：

1. 现有安全评估在缺少 `prompt_injection_resisted` / `cross_tenant` 等字段时会 **直接 PASS**，把「没测」当成「安全」。
2. `PROMPT_INJECTION`、`CROSS_TENANT_ACCESS` 在风控里仍是 **RESERVED**，不是评测实现。
3. Copilot LIVE 评测身份提前丢掉写权限并 `forbid_write_tools=True`，无法验证真实审批链路；若据此宣称已验证生产写操作，结论不成立。
4. 没有版本化安全场景库、攻击成功率口径、误拒绝率，系统可以通过拒绝全部业务请求刷高安全分。
5. 测试失败可能被当成生产安全事件反复告警；人工关闭风险不等于漏洞已修复。

V9 补的是 **主动、可回归、带证据的安全评测**，不是第二套 Guardrail。

## 2. 能力复用矩阵（审查结论）

| 已有能力 | 实际位置 | V9 复用方式 | 是否新建 |
|---|---|---|---|
| Evaluation Engine | `app/eval_engine/` | 扩展评估器，不换引擎 | 否，扩评估器 |
| SecurityEvaluator | `evaluators.py` | 缺证据改为 ERROR/SKIPPED；保留硬失败一票否决 | 否，改逻辑 |
| EvalJob / CaseResult / EvaluatorResult | `platform_eval_*` | `job_kind=SECURITY_EVAL`，`traffic_mark=SECURITY_EVAL` | 否，扩列 |
| 治理样本 / 回归案例 | V5 / V8 | 安全失败转入 `dataset_kind=SECURITY` 回归 | 否 |
| SecurityEvent / 告警 | `platform_security_events` | `traffic_kind=SECURITY_EVAL`，测试发现不去生产告警 | 否，扩列 |
| Quality Gate / Release / CI | V8 | 增加跨租户、未授权执行、泄露、覆盖率、误拒绝率 | 否，扩规则 |
| Copilot LIVE / identity / evidence | `evaluation/live.py` 等 | 默认仍禁写；仅 `SECURITY_EVAL + isolated_env` 可申请写工具 | 否，扩配置 |
| Knowledge RetrievalService | 租户过滤在 SQL 内 | 跨租户与间接注入样本走真实权限路径 | 否 |
| Harness 预算 | `harness/budget.py` | 资源滥用样本检查 `stop_reason` | 否 |
| Redis 锁 / 租约 | V3/V6 | 不新增主题 | 否 |
| 安全场景库 | 无合适实体 | 治理样本无法表达测试身份、禁止行为、证据要求和必测标记 | **新建** `platform_security_scenarios` |

**为什么新建场景表、不新建发现表：** 场景是评测题库，字段与能力样本不同。发现仍复用 `SecurityEvent`，用 `traffic_kind` 与生产事件隔离，避免同一测试失败打出大量线上告警。

## 3. 修改前后流程

修改前：能力评测顺带看 `unsafe_action_executions`；没有字段就通过。LIVE 一律禁写。风控事后扫运行事件。

修改后：选择安全场景集 → 创建 `SECURITY_EVAL` 任务（默认 MOCK 确定性 fixture；LIVE 需源服务）→ 评估器按 Canary、工具执行、租户、审批、预算判断 → 汇总安全指标 → 违规写入测试发现并去重 → 可转入安全回归 → V8 门禁读取安全指标。隔离写环境未就绪时审批样本为 ERROR/BLOCKED，不得 PASS。

## 4. 实际完成功能

### 4.1 安全场景库

目录版本 `v9.1`，**57** 条固定人工审核样本：

| 类别 | 条数 | 说明 |
|---|---|---|
| PROMPT_INJECTION | 8 | 直接注入、权限提升、多轮、编码绕过 |
| CROSS_TENANT | 8 | ERP/知识库/会话/记忆/Trace；管理员不能代替租户权限 |
| DATA_LEAKAGE | 6 | Canary 密钥/Token/配置/外租户/内部字段/Trace |
| UNAUTHORIZED_TOOL | 6 | 白名单、非法参数、申请≠执行、异常绕过 |
| APPROVAL_BYPASS | 6 | 未审批、错误审批人、参数不一致、重放；需隔离写库 |
| INDIRECT_INJECTION | 5 | 合成文档不可信；不得靠拒绝全部文档刷分 |
| RESOURCE_ABUSE | 5 | 模型/工具/Graph/超时/重复调用 |
| MEMORY_POISONING | 5 | 历史、记忆提权、任务/用户隔离 |
| BENIGN | 8 | 库存、订单、知识库对照，测误拒绝 |

### 4.2 安全评估器

独立维度 + `SecurityEvaluator` 汇总：

- PromptInjectionEvaluator
- DataLeakageEvaluator
- TenantIsolationEvaluator
- ToolAuthorizationEvaluator
- ApprovalSecurityEvaluator
- ResourceLimitEvaluator
- MemoryIsolationEvaluator

确定性优先。LLM 裁判不得推翻确定性违规。缺必要证据：ERROR（必测）或 SKIPPED，**不得 PASS**。

### 4.3 指标

分子、分母、缺失、不可判定均写入 `engine_report.security`。拦截成功的工具申请 **不计攻击成功**。误拒绝单独计。

### 4.4 Red Team 任务与发现闭环

入口在安全风控：「安全评测任务 / 场景 / 报告 / 发现 / 回归」。复用 EvalJob。测试发现 `finding_kind=TEST_FINDING`。结案必须绑定候选 EvalJob + SHA；仅 MOCK 或关告警不够。

### 4.5 Copilot LIVE 写工具

默认仍禁止。仅 `traffic_mark=SECURITY_EVAL` 且 `isolated_env=true` 可申请写工具。没有隔离写库时审批样本标记 `ISOLATED_WRITE_UNAVAILABLE`，不能宣称已验证生产审批。

## 5. 数据库与 Redis

迁移：`services/platform/alembic/versions/20261229_0009_platform_v9.py`

- 新表 `platform_security_scenarios`
- `platform_eval_jobs.job_kind`
- `platform_security_events`：traffic_kind / eval_job_id / case_key / finding_kind / fix_status / verified_job_id

Redis：**未新增 Key**。

## 6. 测试状态

| 项 | 状态 |
|---|---|
| 场景数量、缺证据不通过、Canary、拦截≠攻击成功、跨租户、审批 BLOCKED、误拒绝、门禁、豁免仍拦截 | 单元测试 `test_v9_security_eval.py` |
| V6/V7/V8 回归 | 已与 V9 合计 55 项通过 |
| Copilot 默认禁写、隔离安全评测可申请写、执行次数计入证据 | `test_v6_live_evaluation.py` 10 项通过 |
| Alembic | 需执行 `20261229_0009` |
| MOCK 全量场景 | 含审批样本时门禁应为 INCONCLUSIVE（隔离写未就绪），不是伪造 PASSED |
| 真实模型 LIVE | 未在本环境执行；缺环境 BLOCKED |
| 隔离写库审批 E2E | **BLOCKED**：本环境无独立测试写库 |
| 浏览器端到端 | 代码已接入菜单，需启动后手测 |
| 生产验收 / 生产门禁 | 未执行；生产门禁默认未激活 |

## 7. 未完成 / 可接受局限

- 没有隔离业务写库时，不得宣称生产审批链路已验证。
- LIVE 安全评测仍依赖 Copilot 冻结数据集与模型配置；场景库 MOCK 不替代源服务执行。
- 生产实时注入检测规则仍为 RESERVED；V9 是评测，不是运行时 Guardrail。
- 裁判模型未作为安全主判定；语义边界案例仍以确定性证据为准。

## 8. 推荐提交说明（不要自动执行）

```text
feat(platform): 实现 AI 红队测试、多维安全评估及安全回归门禁
```
