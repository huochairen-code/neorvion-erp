from __future__ import annotations

from typing import Any

import httpx

from app.core.config import settings
from app.core.exceptions import AppError


class SourceClient:
    """调用源服务 Platform 导出接口。只带内部密钥，不转发用户 JWT。"""

    def __init__(self, base_url: str, service: str) -> None:
        self.base_url = base_url.rstrip("/")
        self.service = service
        self._client = httpx.AsyncClient(
            timeout=settings.source_timeout_seconds,
            trust_env=False,
            headers={
                "X-Internal-Key": settings.iam_internal_key,
                "X-Neorvion-Service": "platform",
            },
        )

    async def close(self) -> None:
        await self._client.aclose()

    async def get(
        self,
        path: str,
        *,
        tenant_id: int | None = None,
        params: dict[str, Any] | None = None,
        extra_headers: dict[str, str] | None = None,
    ) -> Any:
        return await self._request(
            "GET", path, tenant_id=tenant_id, params=params, extra_headers=extra_headers
        )

    async def post(
        self,
        path: str,
        *,
        tenant_id: int | None = None,
        params: dict[str, Any] | None = None,
        json: dict[str, Any] | None = None,
        extra_headers: dict[str, str] | None = None,
    ) -> Any:
        return await self._request(
            "POST",
            path,
            tenant_id=tenant_id,
            params=params,
            json=json,
            extra_headers=extra_headers,
        )

    async def patch(
        self,
        path: str,
        *,
        tenant_id: int | None = None,
        json: dict[str, Any] | None = None,
        params: dict[str, Any] | None = None,
        extra_headers: dict[str, str] | None = None,
    ) -> Any:
        return await self._request(
            "PATCH",
            path,
            tenant_id=tenant_id,
            params=params,
            json=json,
            extra_headers=extra_headers,
        )

    async def _request(
        self,
        method: str,
        path: str,
        *,
        tenant_id: int | None,
        params: dict[str, Any] | None = None,
        json: dict[str, Any] | None = None,
        extra_headers: dict[str, str] | None = None,
    ) -> Any:
        headers: dict[str, str] = dict(extra_headers or {})
        if tenant_id is not None:
            headers["X-Tenant-ID"] = str(tenant_id)
        url = f"{self.base_url}{path}"
        try:
            response = await self._client.request(
                method, url, headers=headers, params=params, json=json
            )
        except httpx.HTTPError as exc:
            raise AppError(
                f"{self.service} 暂时不可用",
                code=50382,
                status_code=503,
                data={"service": self.service},
            ) from exc
        if response.status_code >= 400:
            detail = _safe_message(response)
            raise AppError(
                detail or f"{self.service} 返回 {response.status_code}",
                code=response.status_code if response.status_code >= 400 else 50200,
                status_code=min(response.status_code, 503) if response.status_code >= 400 else 502,
                data={"service": self.service, "status": response.status_code},
            )
        payload = response.json()
        if isinstance(payload, dict) and "data" in payload:
            return payload["data"]
        return payload


def _safe_message(response: httpx.Response) -> str:
    try:
        body = response.json()
    except Exception:
        return response.text[:200]
    if isinstance(body, dict):
        message = body.get("message")
        if isinstance(message, str):
            return message[:300]
    return ""
