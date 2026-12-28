#!/usr/bin/env python3
"""触发并等待 Platform AI 质量门禁。

退出码：
  0  PASSED（或合法非安全豁免）
  1  FAILED / INCONCLUSIVE / 超时 / 网络 / 版本不匹配
  2  未启用（调用方若把本脚本放在 if: enabled 之外时使用；本脚本默认未启用也返回 0 以免破坏现有发布）

环境变量：
  PLATFORM_QUALITY_GATE_ENABLED  true 才真正拦截
  PLATFORM_BASE_URL              例如 http://127.0.0.1:8014
  IAM_BASE_URL                   签发服务 Token
  CI_SERVICE_ID / CI_SERVICE_SECRET
  PLATFORM_TENANT_ID
  GIT_SHA
  IMAGE_DIGEST                   可选
  PLAN_ID / CANDIDATE_JOB_ID     可选
  GATE_TIMEOUT_SECONDS           默认 900
  GATE_POLL_SECONDS              默认 15
"""

from __future__ import annotations

import json
import os
import sys
import time
import urllib.error
import urllib.request

EXIT_PASS = 0
EXIT_BLOCK = 1
EXIT_SKIP = 0


def _env(name: str, default: str = "") -> str:
    return os.environ.get(name, default).strip()


def _request(method: str, url: str, *, token: str | None = None, payload: dict | None = None, timeout: int = 30) -> dict:
    data = None if payload is None else json.dumps(payload).encode("utf-8")
    headers = {"Accept": "application/json", "Content-Type": "application/json"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            body = resp.read().decode("utf-8")
            return json.loads(body) if body else {}
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", errors="replace")
        raise RuntimeError(f"HTTP {exc.code} {url}: {detail[:500]}") from exc
    except urllib.error.URLError as exc:
        raise RuntimeError(f"网络异常 {url}: {exc}") from exc


def _unwrap(resp: dict) -> dict:
    if isinstance(resp.get("data"), dict):
        return resp["data"]
    return resp


def issue_service_token() -> str:
    iam = _env("IAM_BASE_URL").rstrip("/")
    payload = {
        "service_id": _env("CI_SERVICE_ID"),
        "client_secret": _env("CI_SERVICE_SECRET"),
        "audience": "neorvion-platform",
        "tenant_id": int(_env("PLATFORM_TENANT_ID")),
        "scopes": ["eval:ci:read", "eval:ci:gate"],
    }
    resp = _request("POST", f"{iam}/api/v1/service-tokens", payload=payload)
    data = _unwrap(resp)
    token = data.get("access_token") or data.get("token")
    if not token:
        raise RuntimeError("IAM 未返回服务 Token")
    return str(token)


def main() -> int:
    enabled = _env("PLATFORM_QUALITY_GATE_ENABLED").lower() in {"1", "true", "yes"}
    if not enabled:
        print("BLOCKED: 生产 AI 质量门禁未激活（PLATFORM_QUALITY_GATE_ENABLED!=true），不拦截现有发布流程。")
        return EXIT_SKIP

    base = _env("PLATFORM_BASE_URL").rstrip("/")
    git_sha = _env("GIT_SHA") or _env("GITHUB_SHA")
    tenant_id = _env("PLATFORM_TENANT_ID")
    if not base or not git_sha or not tenant_id:
        print("缺少 PLATFORM_BASE_URL / GIT_SHA / PLATFORM_TENANT_ID，阻止发布。", file=sys.stderr)
        return EXIT_BLOCK
    if not _env("CI_SERVICE_ID") or not _env("CI_SERVICE_SECRET") or not _env("IAM_BASE_URL"):
        print("缺少 CI 服务身份或 IAM_BASE_URL，禁止使用管理员账号绕过。", file=sys.stderr)
        return EXIT_BLOCK

    try:
        token = issue_service_token()
    except Exception as exc:  # noqa: BLE001
        print(f"签发 CI Token 失败，阻止发布：{exc}", file=sys.stderr)
        return EXIT_BLOCK

    trigger = {
        "tenant_id": int(tenant_id),
        "git_commit_sha": git_sha,
        "image_digest": _env("IMAGE_DIGEST") or None,
        "service_version": _env("SERVICE_VERSION") or None,
        "plan_id": int(_env("PLAN_ID")) if _env("PLAN_ID") else None,
        "candidate_job_id": int(_env("CANDIDATE_JOB_ID")) if _env("CANDIDATE_JOB_ID") else None,
        "baseline_job_id": int(_env("BASELINE_JOB_ID")) if _env("BASELINE_JOB_ID") else None,
        "candidate_environment": _env("CANDIDATE_ENVIRONMENT") or "ci",
        "idempotency_key": _env("GATE_IDEMPOTENCY_KEY") or f"ci:{tenant_id}:{git_sha}:{_env('PLAN_ID') or 0}",
    }
    trigger = {key: value for key, value in trigger.items() if value is not None}

    try:
        created = _unwrap(_request("POST", f"{base}/api/v1/ci/releases", token=token, payload=trigger))
    except Exception as exc:  # noqa: BLE001
        print(f"触发发布评估失败，阻止发布：{exc}", file=sys.stderr)
        return EXIT_BLOCK

    assessment_id = created.get("id")
    print(json.dumps({"triggered": created}, ensure_ascii=False, indent=2))

    timeout = int(_env("GATE_TIMEOUT_SECONDS") or "900")
    interval = max(int(_env("GATE_POLL_SECONDS") or "15"), 3)
    deadline = time.time() + timeout
    last: dict = created
    retries = 0
    while time.time() < deadline:
        try:
            if assessment_id:
                last = _unwrap(_request("GET", f"{base}/api/v1/ci/releases/{assessment_id}", token=token))
            else:
                last = _unwrap(
                    _request(
                        "GET",
                        f"{base}/api/v1/ci/gates?tenant_id={tenant_id}&git_commit_sha={git_sha}",
                        token=token,
                    )
                )
            retries = 0
        except Exception as exc:  # noqa: BLE001
            retries += 1
            print(f"查询门禁失败（{retries}）：{exc}", file=sys.stderr)
            if retries >= 3:
                return EXIT_BLOCK
            time.sleep(interval)
            continue
        status = str(last.get("status") or "PENDING").upper()
        print(f"gate status={status} sha={last.get('git_commit_sha')} job={last.get('candidate_job_id')}")
        if status == "PASSED":
            print(json.dumps({"gate": last}, ensure_ascii=False, indent=2))
            return EXIT_PASS
        if status in {"FAILED", "INCONCLUSIVE", "REJECTED"}:
            print(json.dumps({"gate": last}, ensure_ascii=False, indent=2), file=sys.stderr)
            return EXIT_BLOCK
        time.sleep(interval)

    print("等待门禁超时，阻止发布。", file=sys.stderr)
    print(json.dumps({"gate": last}, ensure_ascii=False, indent=2), file=sys.stderr)
    return EXIT_BLOCK


if __name__ == "__main__":
    sys.exit(main())
