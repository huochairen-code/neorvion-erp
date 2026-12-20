# Platform V3 学习指南

配套实现：[v3-development-summary.md](v3-development-summary.md)

贯穿场景：**线上 Copilot 查销售订单失败 → Platform 发现候选 → 人工确认进回归集 → 定时 REPLAY → 和基线对比 → 质量门禁 → 写进治理日报。**

先读第一层，再按推荐顺序打开源码。第三层不阻塞开发。

---

# 第一层：必学内容

## 1. 开发背景

V1 解决「去哪看」。V2 解决「这一次请求卡在哪、两次评测能不能比」。V3 解决「以后能不能自动回归、发布前能不能给出质量判定」。

## 2. V1、V2、V3 的关系

可以把 Platform 想成医院质控：

- V1 建了病历室和化验室门口。
- V2 把化验单和病程对上号。
- V3 规定复查计划、把误诊收进考题、出院前开会签字。

## 3. 持续评测通俗解释

持续评测不是每天拿生产用户当小白鼠。它是：冻结一套题，按计划用 **Replay** 再跑一遍，看新版本有没有把旧题做错。

LIVE 端到端会碰到真实写订单，本项目未通过写操作安全验收，持续评测禁止 END_TO_END。

## 4. 调度器与 Worker

- **调度器**：看表，发现「到点了」的计划，写入一条 QUEUED 任务。
- **Worker**：把任务领走，调用 Copilot/Knowledge 评测执行器。
- **执行器**：真正跑题目的还是源服务。

不要说「Platform 自己跑 Agent」。

## 5. Quality Gate 的作用

门禁回答的是「能不能认为质量可接受」，不是「模型准确率是多少」。样本不够、评测没跑完、安全题没跑，必须 **INCONCLUSIVE**，不能假装通过。

百分点：80% 变成 75%，下降 5 个百分点。  
相对百分数：同样变化相对原来下降 6.25%。两者不能混。

## 6. 自动发现与人工确认

自动发现只能生成 **DRAFT**。预期结果空着也可以。模型帮忙写的预期必须标明 `LLM_ASSIST`，仍要人确认。确认后才允许写入租户自己的数据集并冻结新版本。

## 7. Harness 与 Platform

Harness 管一次对话怎么执行、工具能不能调。Platform 管跨服务运营和质量治理。交集是运行记录和评测，职责不同。

## 8. 总流程

```mermaid
flowchart TD
  A[源服务执行] --> B[同步与 Trace]
  B --> C[扫描候选 DRAFT]
  C --> D[管理员确认预期]
  D --> E[冻结新数据集版本]
  E --> F[评测计划到期]
  F --> G[调度器写任务]
  G --> H[Worker 调源评测]
  H --> I[对比与门禁]
  I --> J[发布评估]
  J --> K[治理报告]
```

## 9. 操作指南

1. 启动 IAM、Platform、Copilot、Knowledge（以及需要的 ERP）。
2. Platform：`cd services/platform && uv run alembic upgrade head && uv run python -m app`。
3. 前端：`pnpm --filter @neorvion/platform dev`，默认 http://localhost:8020。
4. 使用具备 `platform_role=ADMIN` 的 IAM 账户登录。
5. 数据中台先同步 Copilot。
6. 评测中台同步对象，创建持续评测计划（REPLAY）。
7. 回归案例页扫描候选，补充预期后确认。
8. 跑一次计划，到版本对比和质量门禁查看结果。
9. 发布评估里选择基线/候选任务，人工批准或拒绝。
10. 治理报告生成日报，核对该窗口是否写明数据缺口。

## 10. 面试核心问题（先会讲）

1. 为什么需要评测中台？因为线上失败原因很多，准确率一个数字不够发布。
2. 如何避免自动评测重复跑？窗口唯一键 + CAS 领取，不信 Redis 队列。
3. 如何控制成本？REPLAY、并发、频率、Token 预算、暂停。
4. 为什么准确率提升不能直接上线？口径、安全、延迟、关键案例都可能更差。

---

# 第二层：核心实现

## 1. 调用链

| 步骤 | 文件 / 方法 | 输入 | 处理 | 输出 | 下一步 |
|---|---|---|---|---|---|
| 1 | `EvalPlanService.create_plan` | 名称、target、间隔 | 校验租户和 REPLAY | `platform_eval_plans` | 等待调度或手动触发 |
| 2 | `scheduler_loop` | 到期计划 | Redis 锁 + `dispatch_due` | QUEUED `EvalJob` | Worker |
| 3 | `EvaluationHubService.execute_job` | job_id | CAS claim，有 source_run_id 只 collect | 源 run_id | 源执行器 |
| 4 | Copilot `create_run` / Knowledge `start` | 冻结版本、REPLAY | 源 worker 跑题 | metrics / cases | collect |
| 5 | `apply_quality_gate` | 任务指标、可选基线 | 不足则 INCONCLUSIVE | gate_status | 发布评估 |
| 6 | `CandidateDiscoveryService.scan` | 24h 事件 | 指纹去重 upsert DRAFT | 回归案例 | 人工确认 |
| 7 | `confirm_regression` | 预期、是否 freeze | 调源 add_case + freeze | 新 version id | 后续计划使用新版本 |
| 8 | `ReleaseAssessmentService.evaluate` | 候选/基线 | 对比 + 门禁快照 | 发布状态 | 人工决策 |
| 9 | `GovernanceReportService.generate` | 日/周窗口 | 统计入库数据 | Markdown | 页面导出 |

## 2. 最值得学习的文件

1. `services/platform/app/services/eval_plans.py` — 计划、去重、频率、并发。
2. `services/platform/app/services/quality_gate.py` — 门禁纯函数，百分点口径。
3. `services/platform/app/tasks/worker.py` — 调度器与恢复循环。
4. `services/platform/app/services/candidates.py` — 自动发现但不自动当真。
5. `services/platform/app/services/release.py` — 发布评估与不可豁免安全门禁。

推荐阅读顺序：`schedule.py` → `eval_plans.py` → `worker.py` → `evaluation.py` → `quality_gate.py` → `candidates.py` → `release.py` → `reports.py`。

## 3. 数据模型要点

- 计划所有权：`tenant_id` + `target_id` FK。
- 任务幂等：全局 `idempotency_key`；计划内 `(plan_id, trigger_key)` 部分唯一。
- 回归去重：`(tenant_id, source_service, source_case_id, source_trace_id)`，另有 fingerprint。
- 门禁结果保存 `policy_snapshot`，以后改策略不影响历史判定。
- 报告 `idempotency_key` 防止同一窗口重复生成。
- 事务：创建计划/任务与审计同事务；源 HTTP 在 commit 之后由 worker 发起。

本部分涉及 PostgreSQL 与 Redis。V3 新增表见迁移 `20261220_0003_platform_v3.py`。

## 4. Redis

| Key | Value | TTL | 原因 |
|---|---|---|---|
| `platform:lock:scheduler:tick` | 随机 token | 25s | 多实例只允许一个调度器打勾 |
| `platform:lock:eval:{id}` | token | 300s | 辅助互斥，失败时退回 DB CAS |

锁过期或 Worker 崩溃：租约过期后 recover 再领。已有 `source_run_id` 只收集，不二次启动。预算字段在任务行上，重复领取不会再 POST 源 run。

## 5. 状态

计划：`enabled` + `paused`。  
任务：QUEUED → RUNNING → SUCCESS/FAILED/CANCELLED。  
回归：DRAFT → CONFIRMED/REJECTED。  
门禁：PENDING/PASSED/FAILED/INCONCLUSIVE。  
发布：DRAFT/RUNNING/PASSED/FAILED/INCONCLUSIVE/WAIVED/REJECTED。  
风险关闭 ≠ 安全评测通过。

## 6. 实际验证

单元测试：`services/platform/tests/test_v3_governance.py`。  
需要数据库时：`uv run alembic upgrade head`。  
浏览器：登录后走评测计划 → 回归 → 门禁 → 报告。本环境未宣称 E2E 已通过。

## 7. 异常

- 源服务 503：任务 FAILED，计划下次再试，不伪造成功。
- Redis 宕机：调度锁放行，靠唯一键防重复任务。
- 计划暂停：到期也不入队。
- 确认但不写预期：400。
- 安全失败还要豁免：403。

---

# 第三层：深入研究

这些不阻塞 V3 功能。

1. **分布式调度**：当前单库 + 锁足够。任务量到十万级再考虑分片和时间轮。
2. **幂等**：唯一键给的是 at-most-one 任务行，不是源服务 exactly-once。源 Copilot create_run 另有幂等键。
3. **快照**：requested / runtime / archived 三层。不能用「现在的配置」解释「当时的分数」。
4. **统计解释**：通过率分母是完成样本；INCONCLUSIVE 不是失败也不是通过。
5. **自动化治理局限**：发现的是症状。配置变化与指标变化同时出现，只说明相关，不是因果。
6. **Trace 规模**：现在 PostgreSQL JSONB 够用。千万级要按时间分区或冷热分离，不是上 Elasticsearch 的充分理由。
7. **CI/CD 门禁**：已有查询接口。接流水线时仍要人工看 INCONCLUSIVE。
8. **Harness 演进**：观测字段应对齐语义，不要把 LangGraph checkpointer 搬进 Platform。

---

# 面试题与回答模板

## 数据中台及可靠性

1. **AI 应用为什么要数据中台？**  
   源服务各记各的。没有统一增量同步和口径，评测和风控只能看截图。本项目同步的是指标和运行摘要，不是数仓。

2. **如何保证同步不丢、不重？**  
   复合游标 + overlap，页成功才前进；事件唯一键 upsert；任务 CAS 租约。Redis 锁失败会放行，所以数据库约束才是底线。

3. **为什么不用 Kafka？**  
   当前是运营拉取，量级是管理员看数。Kafka 解决的是多生产者高吞吐，不是现在的问题。

4. **Trace 是采集的吗？**  
   多数是 `RECONSTRUCTED`，由 AgentRun/ToolRun/RetrievalLog 拼起来。不要说已经上了 OTel Collector。

5. **指标缺失为什么不能当 0？**  
   0 会看起来像「今天没人用模型」。availability=UNAVAILABLE 才诚实。

6. **如果数据到千万级？**  
   先按时间分区和冷数据归档，保留引用 ID。不要先上 ClickHouse 再找需求。

## AI 可观测性

7. **如何定位 Agent 失败原因？**  
   先 Trace 看失败 span，再看归因码。没有证据就 UNKNOWN，不要编根本原因。

8. **工具调用次数能当正确性吗？**  
   不能。列表查询本来就会多次调用。本项目重复调用规则排除 list 类工具。

## AI 持续评测

9. **什么是持续评测？**  
   固定数据集版本，按计划重复跑，比较和基线的差异。不是每天抽查生产用户。

10. **如何避免重复执行？**  
    `trigger_key` 唯一 + claim CAS。调度器重启只会再发现同一窗口，插入冲突则返回旧任务。

11. **如何控制成本？**  
    只 REPLAY、限制并发和频率、Token 预算、可暂停。估算值标 estimate，不等于账单。

12. **为什么数据集要版本？**  
    题目变了，分数不能和上周比。冻结后只增新版本。

13. **线上失败怎么进回归集？**  
    扫描生成 DRAFT → 人补预期 → 写入租户数据集 → freeze。禁止静默改冻结集，禁止复制到全局集。

14. **模型准确率提升能否上线？**  
    不够。还要看关键案例、延迟、Token、安全评测和口径是否可比。

## 质量门禁

15. **如何设计发布质量门禁？**  
    固定阈值 + 相对基线（比率和百分点分开）+ 关键案例 + 安全必须跑完。历史结果保存策略快照。

16. **INCONCLUSIVE 为什么存在？**  
    没跑完或样本不够时，既不能通过也不能当回归，否则会鼓励「少跑点题就过关」。

## 安全风控

17. **自动化风控和实时 Guardrail 区别？**  
    Guardrail 在请求路径拒绝越权。Platform 事后扫描和聚合。Platform 宕机不应让 ToolPolicy 失效。

18. **如何保证跨租户安全？**  
    平台角色与租户角色分离；列表和详情都按 grant 过滤；空授权不是全部租户。

19. **风险关闭等于安全评测通过吗？**  
    不等于。关闭是运营处置，评测通过是回归集上的证据。

## Harness 与治理

20. **Harness 与 Platform 关系？**  
    Harness 执行一次任务。Platform 观察许多次任务并决定质量是否可接受。不要做第二个 Runtime。

21. **为什么没用 Flink？**  
    没有无限事件流要对齐。定时扫描数据库就够。

---

以上回答必须能指到本仓库文件。不要编造 QPS、集群规模或生产事故。
