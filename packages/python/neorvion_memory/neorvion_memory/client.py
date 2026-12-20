"""跨服务 Memory Client。不连接 Copilot 数据库，不缓存用户 Token。"""

from __future__ import annotations

import asyncio
import logging
import time
from typing import Any

import httpx

from neorvion_memory.dto import (
    MemoryCandidateRequest,
    MemoryCandidateResult,
    MemoryItem,
    MemoryQueryRequest,
    MemoryQueryResult,
)
from neorvion_memory.errors import (
    MemoryAuthError,
    MemoryError,
    MemoryUnavailableError,
    MemoryValidationError,
)

logger = logging.getLogger(__name__)

_USER_AUTH_HEADER = "X-User-Authorization"
_REQUEST_ID_HEADER = "X-Request-ID"
_TENANT_HEADER = "X-Tenant-ID"


class ServiceTokenProvider:
    """在进程内复用未过期的 Service Token；用户 Token 不得进入本缓存。"""

    def __init__(
        self,
        *,
        token_url: str,
        service_id: str,
        client_secret: str,
            timeout_seconds: float = 5.0,
            service_code: str = "",
    ) -> None:
        self.token_url = token_url.rstrip("/")
        self.service_id = service_id
        self.client_secret = client_secret
        self.timeout_seconds = timeout_seconds
        self.service_code = service_code
        self.service_code: str = ""
        self._cache: dict[tuple[str, int, tuple[str, ...]], tuple[str, float]] = {}
        self._lock = asyncio.Lock()

    async def token(
        self,
        *,
        audience: str,
        tenant_id: int,
        scopes: list[str],
        resources: dict[str, list[str]] | None = None,
    ) -> str:
        key = (audience, tenant_id, tuple(sorted(set(scopes))))
        cached = self._cache.get(key)
        now = time.monotonic()
        if cached and cached[1] > now + 30:
            return cached[0]
        async with self._lock:
            cached = self._cache.get(key)
            if cached and cached[1] > time.monotonic() + 30:
                return cached[0]
            if not self.token_url or not self.service_id or not self.client_secret:
                raise MemoryUnavailableError("服务身份未配置", code=50391, status_code=503)
            try:
                async with httpx.AsyncClient(timeout=self.timeout_seconds, trust_env=False) as client:
                    response = await client.post(
                        self.token_url,
                        json={
                            "service_id": self.service_id,
                            "client_secret": self.client_secret,
                            "audience": audience,
                            "tenant_id": tenant_id,
                            "scopes": sorted(set(scopes)),
                            "resources": resources
                            or ({"service": [self.service_code]} if self.service_code else {}),
                        },
                    )
            except httpx.HTTPError as exc:
                raise MemoryUnavailableError("IAM 服务身份签发暂时不可用", code=50392, status_code=503) from exc
            if response.status_code in {401, 403}:
                raise MemoryAuthError("IAM 拒绝服务身份", code=40392, status_code=response.status_code)
            if response.status_code >= 400:
                raise MemoryUnavailableError("IAM 服务身份签发失败", code=50392, status_code=503)
            body = response.json()
            data = body.get("data") if isinstance(body, dict) else None
            if not isinstance(data, dict) or not data.get("access_token"):
                raise MemoryUnavailableError("IAM 服务身份响应无效", code=50392, status_code=503)
            value = str(data["access_token"])
            ttl = max(1, int(data.get("expires_in") or 0))
            self._cache[key] = (value, time.monotonic() + ttl)
            return value

    def invalidate(self) -> None:
        self._cache.clear()


class MemoryClient:
    """调用统一 Memory API。失败时返回降级结果，不阻断主问答。"""

    def __init__(
        self,
        *,
        base_url: str,
        token_provider: ServiceTokenProvider | None,
        audience: str = "neorvion-copilot",
        timeout_seconds: float = 2.5,
        enabled: bool = True,
        service_code: str = "",
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.token_provider = token_provider
        self.audience = audience
        self.enabled = enabled
        self.service_code = service_code
        self._client = httpx.AsyncClient(
            timeout=httpx.Timeout(timeout_seconds, connect=min(1.5, timeout_seconds)),
            transport=transport,
            trust_env=False,
        )

    async def aclose(self) -> None:
        await self._client.aclose()

    async def query_memories(
        self,
        payload: MemoryQueryRequest,
        *,
        user_access_token: str,
        tenant_id: int,
        request_id: str | None = None,
        scopes: list[str] | None = None,
    ) -> MemoryQueryResult:
        """查询当前用户有权使用的 ACTIVE 记忆。权限错误不重试。"""
        if not self.enabled or not self.base_url:
            return MemoryQueryResult(degraded=True, degrade_reason="memory_disabled")
        try:
            body = await self._request(
                "POST",
                "/api/v1/internal/memory/query",
                json=payload.model_dump(),
                user_access_token=user_access_token,
                tenant_id=tenant_id,
                request_id=request_id or payload.request_id,
                scopes=scopes or ["memory:service:read"],
                retry_server_error=True,
            )
            return MemoryQueryResult.model_validate(body)
        except MemoryAuthError:
            logger.warning("memory query denied tenant_id=%s", tenant_id)
            raise
        except MemoryError as exc:
            logger.warning("memory query degraded tenant_id=%s code=%s", tenant_id, exc.code)
            return MemoryQueryResult(degraded=True, degrade_reason=exc.message[:80])
        except Exception:
            logger.warning("memory query failed tenant_id=%s", tenant_id, exc_info=True)
            return MemoryQueryResult(degraded=True, degrade_reason="memory_unavailable")

    async def submit_candidate(
        self,
        payload: MemoryCandidateRequest,
        *,
        user_access_token: str,
        tenant_id: int,
        request_id: str | None = None,
        scopes: list[str] | None = None,
    ) -> MemoryCandidateResult:
        """提交 CANDIDATE。同一 request_id 重复提交保持幂等。"""
        if not self.enabled or not self.base_url:
            raise MemoryUnavailableError("记忆服务未启用", code=50393, status_code=503)
        body = await self._request(
            "POST",
            "/api/v1/internal/memory/candidates",
            json=payload.model_dump(),
            user_access_token=user_access_token,
            tenant_id=tenant_id,
            request_id=request_id or payload.request_id,
            scopes=scopes or ["memory:service:candidate"],
            retry_server_error=True,
        )
        return MemoryCandidateResult.model_validate(body)

    async def _request(
        self,
        method: str,
        path: str,
        *,
        json: dict[str, Any],
        user_access_token: str,
        tenant_id: int,
        request_id: str | None,
        scopes: list[str],
        retry_server_error: bool,
    ) -> dict[str, Any]:
        if not user_access_token.strip():
            raise MemoryAuthError("缺少用户身份", code=40100, status_code=401)
        if self.token_provider is None:
            raise MemoryUnavailableError("服务身份未配置", code=50391, status_code=503)
        service_token = await self.token_provider.token(
            audience=self.audience,
            tenant_id=tenant_id,
            scopes=scopes,
            resources={"service": [self.service_code]} if self.service_code else None,
        )
        headers = {
            "Authorization": f"Bearer {service_token}",
            _USER_AUTH_HEADER: f"Bearer {user_access_token}",
            _TENANT_HEADER: str(tenant_id),
        }
        if request_id:
            headers[_REQUEST_ID_HEADER] = request_id
        last_error: MemoryError | None = None
        attempts = 2 if retry_server_error else 1
        for attempt in range(attempts):
            try:
                response = await self._client.request(
                    method,
                    f"{self.base_url}{path}",
                    json=json,
                    headers=headers,
                )
            except httpx.TimeoutException as exc:
                last_error = MemoryUnavailableError("Memory API 超时", code=50394, status_code=503)
                if attempt + 1 >= attempts:
                    raise last_error from exc
                continue
            except httpx.HTTPError as exc:
                last_error = MemoryUnavailableError("Memory API 不可用", code=50395, status_code=503)
                if attempt + 1 >= attempts:
                    raise last_error from exc
                continue
            if response.status_code in {401, 403}:
                raise MemoryAuthError("记忆权限不足或身份无效", code=40380, status_code=response.status_code)
            if response.status_code >= 500:
                last_error = MemoryUnavailableError("Memory API 暂时失败", code=50395, status_code=503)
                if attempt + 1 >= attempts:
                    raise last_error
                continue
            if response.status_code >= 400:
                message, code = _error_payload(response)
                raise MemoryValidationError(message, code=code, status_code=response.status_code)
            body = response.json()
            data = body.get("data") if isinstance(body, dict) else None
            if not isinstance(data, dict):
                raise MemoryValidationError("Memory API 响应无效", code=50290, status_code=502)
            return data
        raise last_error or MemoryUnavailableError("Memory API 不可用", code=50395, status_code=503)


def empty_query_result(*, reason: str) -> MemoryQueryResult:
    return MemoryQueryResult(items=[], used_tokens=0, degraded=True, degrade_reason=reason)


def as_items(rows: list[MemoryItem]) -> list[MemoryItem]:
    return list(rows)


def _error_payload(response: httpx.Response) -> tuple[str, int]:
    try:
        body = response.json()
    except Exception:
        return "记忆请求被拒绝", 40090
    if not isinstance(body, dict):
        return "记忆请求被拒绝", 40090
    message = str(body.get("message") or "记忆请求被拒绝")[:200]
    code = int(body.get("code") or 40090)
    return message, code
