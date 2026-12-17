# Neorvion Platform 前端

独立管理后台，端口 8020，不挂在 ERP Shell 下。

```bash
pnpm --filter @neorvion/platform dev
```

登录走 IAM（8010），业务 API 走 Platform（8014）。Access Token 过期后由本应用调用 IAM refresh，不依赖 Shell。
