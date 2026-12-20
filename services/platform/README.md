# Neorvion Platform V3

统一数据、评测、安全风控中台。独立 FastAPI 服务与独立前端，不挂在 ERP Shell 下。

启动：

```bash
cd services/platform
uv sync
uv run alembic upgrade head
uv run python -m app
```

前端：`pnpm --filter @neorvion/platform dev`，默认 http://localhost:8020 。

平台账户必须在 IAM 中具备 `platform_role=ADMIN|VIEWER`。租户管理员不能凭租户角色登录。

文档：`docs/platform/v3-development-summary.md`、`docs/platform/v3-learning-guide.md`、`docs/platform/platform-architecture-guide.md`。
