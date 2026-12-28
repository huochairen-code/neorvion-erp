# Platform V8 学习指南

配套实现：[v8-development-summary.md](v8-development-summary.md)

贯穿场景：**用户问「查询库存不足的商品」，Agent 错误要求补充 SKU 或没调库存工具。把这次失败收成回归题，修完后用真实候选版本再跑，CI 看门禁决定能不能发。**

先读第一层，再按推荐顺序打开源码。第三层不阻塞开发。

---

# 第一层：必学内容

## 1. 开发背景

V3 能发现失败候选并做发布评估。V5 能把点踩洗成评测题。V6 能真正跑 Copilot。V7 能对比模型和 Prompt。V8 解决的是：这些问题会不会再次漏到生产，以及 CI 测的是不是即将发布的那一版。

## 2. 修改前后对比

修改前：失败是草稿，评测是人手或定时 Replay，门禁是中台记录，发布流程不看它。

修改后：失败有分类和修复状态；审核后进入冻结回归集；候选版本必须带 Git SHA；历史重评不能代替 LIVE；CI 用服务身份问门禁，FAILED / INCONCLUSIVE / 超时都不能发。

## 3. 持续优化闭环

```mermaid
flowchart TD
  A[线上 Trace / 反馈 / 评测失败 / 安全事件] --> B[CandidateDiscovery 分类去重]
  B --> C{失败分类}
  C -->|INFRA / EVALUATOR| D[记录但不自动进回归集]
  C -->|USER_FEEDBACK| E[进入治理样本 仍需审核]
  C -->|AI_CAPABILITY / SECURITY| F[DRAFT 候选]
  F --> G[转治理样本 清洗标注审核]
  G --> H[发布并冻结新数据集版本]
  H --> I[EvalPlan 手动/定时/Commit 触发]
  I --> J{验证类型}
  J -->|DETERMINISTIC| K[规则与 fixture]
  J -->|LIVE_CANDIDATE| L[真实跑候选 Agent/RAG]
  J -->|HISTORICAL_RESCORE| M[只重评旧证据 不能当发布依据]
  K --> N[EvalComparison 分类差异]
  L --> N
  N --> O[Quality Gate]
  O -->|PASSED| P[CI 允许进入生产部署]
  O -->|FAILED / INCONCLUSIVE / PENDING 超时| Q[阻止发布]
```

## 4. CI/CD 门禁流程

```mermaid
flowchart TD
  A[PR] --> B[已有单测 + Platform 确定性测试]
  B --> C[不得使用生产密钥和真实模型凭据]
  D[production 分支] --> E{PLATFORM_QUALITY_GATE_ENABLED}
  E -->|false| F[打印 BLOCKED 不拦截现有部署]
  E -->|true| G[IAM 签发 CI SERVICE Token]
  G --> H[POST /api/v1/ci/releases 幂等]
  H --> I[轮询门禁]
  I -->|PASSED 或合法非安全豁免| J[继续镜像部署]
  I -->|FAILED INCONCLUSIVE 超时 SHA 不匹配| K[非 0 退出 阻止发布]
```

## 5. 源码调用链

```text
失败扫描
  POST /api/v1/eval/candidates/scan
    → CandidateDiscoveryService.scan
        RuntimeEvent / EvalCaseResult / SecurityEvent / Trace / AiFeedback
        classify_failure + similar_fingerprint
        EVAL_CASE + plan_id → source_kind=EVAL_CASE_EVAL 不再触发计划

转入样本
  POST /api/v1/eval/regression-cases/{id}/to-sample
    → OptimizationLoopService.convert_to_sample
        GovernanceDataService._upsert_sample

发布冻结
  POST /api/v1/data/governance/samples/{id}/publish
    → 源数据集新增 case + freeze 新版本
    → 回归案例 fix_status=DATASET_READY

候选评测
  EvalPlan.trigger(COMMIT, event_key=git_sha)
    → EvalJob.verification_class=LIVE_CANDIDATE|DETERMINISTIC
    → worker.schedule_eval → 源服务 LIVE/REPLAY

门禁
  ReleaseAssessmentService.evaluate
    → EvalGovernanceService.compare
    → apply_quality_gate（安全硬失败不可被平均分抵消）

CI
  scripts/ci/platform-quality-gate.py
    IAM /service-tokens  →  POST /api/v1/ci/releases  →  轮询 GET /api/v1/ci/releases/{id}
```

## 6. 3～5 个核心学习文件

1. `services/platform/app/services/failure_taxonomy.py` — 五类失败与去重。
2. `services/platform/app/services/fix_lifecycle.py` — 修复状态，什么不能算已解决。
3. `services/platform/app/services/quality_gate.py` — 门禁纯函数与示例策略。
4. `services/platform/app/services/ci_gate.py` — CI 幂等、制品核对。
5. `scripts/ci/platform-quality-gate.py` — 退出码和超时。

## 7. 数据库 ER 与生命周期

```mermaid
erDiagram
  EvalRegressionCase ||--o| GovernanceSample : sample_id
  GovernanceSample ||--o{ SamplePublication : publishes
  EvalRegressionCase ||--o| EvalJob : verified_job_id
  ReleaseAssessment ||--o| EvalJob : candidate
  ReleaseAssessment ||--o| QualityGateResult : gate
  EvalJob ||--o{ EvalCaseResult : cases
  EvalComparison }o--|| EvalJob : baseline
  EvalComparison }o--|| EvalJob : candidate
```

数据生命周期：DISCOVERED → TRIAGED → DATASET_READY → FIXING → VERIFIED → RELEASED；发布后再出现则 REOPENED。样本侧仍走 V5：COLLECTED → CLEANING → PENDING_LABEL → APPROVED → PUBLISHED。两套状态关联，不互相覆盖。

## 8. Redis

V8 **不新增 Redis Key**。继续用 `platform:lock:eval:{id}`、`platform:lock:scheduler:tick` 和评测租约。最终状态只写 PostgreSQL。Worker 重启后按租约恢复；CI 重复提交靠 `release.idempotency_key` 和 `(plan_id, trigger_key)` 消化。

## 9. 真实操作与验证步骤

低库存案例（不要为了制造失败而改生产代码）：

1. 从失败 Trace、历史评测或已有治理样本拿到「查询库存不足的商品」。
2. 扫描候选或转样本。
3. 清洗、标注期望工具 `erp.inventory.list_low_stock`，审核通过。
4. 发布并冻结新版本。
5. 记录旧版本失败证据（基线 Job）。
6. 对候选 SHA 触发 LIVE/E2E（有模型时）或确定性回归。
7. 检查必要工具和参数。
8. 对比基线与候选。
9. 生成门禁。
10. 跑 `python scripts/ci/platform-quality-gate.py`：未启用打印 BLOCKED 且退出 0；启用后 PASSED 退出 0，其余退出 1。

## 10. 异常处理与安全

- CI 禁止管理员密码、长期业务 Token、硬编码 API Key、无鉴权门禁接口。
- 跨租户：CI Token `tenant_scope` 外返回 403。
- 安全硬失败不可豁免。普通豁免记录审核人、原因、候选版本、有效期。
- 环境不足标记 BLOCKED/INCONCLUSIVE，不伪造通过。
- 预算超限沿用计划 token/cost_budget，超限不得伪造成功。

## 11. 测试结果和未完成事项

见 [v8-development-summary.md](v8-development-summary.md) 第 6、7 节。本环境以单元测试为主；真实模型、浏览器、生产验收未跑满。

## 12. 面试题与通俗回答

**为什么修复 AI 问题后还需要回归评测？**  
修一个工具选择，可能把另一条已经会的库存查询改坏。回归集就是「以前错过的题再考一遍」。

**如何把线上问题变成正式测试样本？**  
先当 DRAFT 候选，洗脱敏、写期望行为、人审通过，再写入租户数据集并冻结新版本。不能直接改历史冻结集。

**如何避免反复改 Agent 导致旧能力退化？**  
关键业务样本必须通过；新增回归数量有上限；发布看的是候选 SHA 的评测，不是某次实验。

**AI 质量门禁和单元测试有什么区别？**  
单元测试测确定代码路径。门禁测模型、Prompt、工具、检索在冻结样本上的真实表现，允许 INCONCLUSIVE，不允许数据不够就 PASSED。

**如何保证 CI 测的是即将发布的版本？**  
评估记录绑定 Git SHA 和镜像 Digest。旧版本评测结果对不上就 INCONCLUSIVE。历史重评不能当发布依据。

**如何处理模型输出不稳定？**  
关键题用工具/参数等结构化断言，而不是把某时刻库存数字当永久答案；覆盖不足或评估器故障返回 INCONCLUSIVE。

**评测失败或评测服务不可用还能不能发布？**  
默认不能。FAILED、INCONCLUSIVE、超时、网络异常都阻止。未搭建评测环境时生产门禁保持未激活，而不是假装通过。

**如何控制持续评测成本？**  
定时默认 REPLAY；普通 PR 只跑确定性测试；LIVE 仅给受信任候选且有 token/cost 预算和并发限制。

---

# 第二层：建议阅读

- `services/platform/app/services/candidates.py`
- `services/platform/app/services/optimization.py`
- `services/platform/app/services/release.py`
- `services/platform/app/api/v1/ci.py`
- `.github/workflows/ci.yml` 与 `deploy-production.yml`

# 第三层：选读

- V3/V5/V6/V7 开发说明，理解为什么不重建表。
- IAM `eval:ci:read` / `eval:ci:gate` 与服务身份只读例外。
