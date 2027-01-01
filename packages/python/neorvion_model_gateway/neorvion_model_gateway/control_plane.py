"""控制面客户端。SDK 不把模型请求转发给 Platform，只拉配置和做预算账本。"""

from __future__ import annotations

import hashlib
import json
from decimal import Decimal
from typing import Any

import httpx

from neorvion_model_gateway.errors import BudgetExceededError, ControlPlaneError, PricingRequiredError
from neorvion_model_gateway.types import (
    GatewaySnapshot,
    ModelRecord,
    PricingRecord,
    ProviderRecord,
    Reservation,
    RoutingPolicy,
    Settlement,
)


def _dec(value: Any) -> Decimal | None:
    if value is None or value == "":
        return None
    return Decimal(str(value))


def snapshot_from_payload(payload: dict[str, Any]) -> GatewaySnapshot:
    providers = tuple(
        ProviderRecord(
            provider_key=str(item["provider_key"]),
            display_name=str(item.get("display_name") or item["provider_key"]),
            protocol=str(item.get("protocol") or "openai_compat"),
            credential_ref=str(item.get("credential_ref") or ""),
            enabled=bool(item.get("enabled", True)),
            extra=item.get("extra") if isinstance(item.get("extra"), dict) else {},
        )
        for item in payload.get("providers") or []
    )
    models = tuple(
        ModelRecord(
            model_key=str(item["model_key"]),
            provider_key=str(item["provider_key"]),
            display_name=str(item.get("display_name") or item["model_key"]),
            provider_model_id=str(item.get("provider_model_id") or item["model_key"]),
            model_type=item.get("model_type") or "CHAT",
            capabilities=tuple(item.get("capabilities") or ()),
            context_window=item.get("context_window"),
            max_output_tokens=item.get("max_output_tokens"),
            stream=bool(item.get("stream", True)),
            function_calling=bool(item.get("function_calling", False)),
            multimodal=bool(item.get("multimodal", False)),
            embedding_dimensions=item.get("embedding_dimensions"),
            embedding_index_version=item.get("embedding_index_version"),
            enabled=bool(item.get("enabled", True)),
            health_state=item.get("health_state") or "REGISTERED",
            timeout_seconds=item.get("timeout_seconds"),
            max_concurrency=item.get("max_concurrency"),
            rpm=item.get("rpm"),
            tpm=item.get("tpm"),
            region=item.get("region"),
            pricing_version=item.get("pricing_version"),
            config_updated_at=item.get("config_updated_at"),
        )
        for item in payload.get("models") or []
    )
    pricing = tuple(
        PricingRecord(
            model_key=str(item["model_key"]),
            pricing_version=str(item["pricing_version"]),
            currency=str(item.get("currency") or "CNY"),
            unit=str(item.get("unit") or "token"),
            input_price=_dec(item.get("input_price")),
            output_price=_dec(item.get("output_price")),
            cached_input_price=_dec(item.get("cached_input_price")),
            unit_quantity=int(item.get("unit_quantity") or 1_000_000),
            image_price=_dec(item.get("image_price")),
            rerank_price=_dec(item.get("rerank_price")),
            effective_from=item.get("effective_from"),
            snapshot=item.get("snapshot") if isinstance(item.get("snapshot"), dict) else {},
        )
        for item in payload.get("pricing") or []
    )
    policies = tuple(
        RoutingPolicy(
            alias=str(item["alias"]),
            version=str(item.get("version") or "1"),
            model_type=item.get("model_type") or "CHAT",
            primary_model_key=item.get("primary_model_key"),
            fallback_model_keys=tuple(item.get("fallback_model_keys") or ()),
            allowed_model_keys=tuple(item.get("allowed_model_keys") or ()),
            tenant_ids=tuple(int(value) for value in (item.get("tenant_ids") or ())),
            source_services=tuple(item.get("source_services") or ()),
            required_capabilities=tuple(item.get("required_capabilities") or ()),
            max_cost=_dec(item.get("max_cost")),
            allow_fallback=bool(item.get("allow_fallback", True)),
            priority=int(item.get("priority") or 100),
            enabled=bool(item.get("enabled", True)),
            extra=item.get("extra") if isinstance(item.get("extra"), dict) else {},
        )
        for item in payload.get("policies") or []
    )
    version = str(payload.get("version") or hashlib.sha256(json.dumps(payload, sort_keys=True, default=str).encode()).hexdigest()[:16])
    return GatewaySnapshot(
        version=version,
        providers=providers,
        models=models,
        pricing=pricing,
        policies=policies,
        redis_hard_limit_required=bool(payload.get("redis_hard_limit_required", True)),
        allow_ungoverned=bool(payload.get("allow_ungoverned", True)),
    )


class MemoryControlPlane:
    def __init__(self, snapshot: GatewaySnapshot | None = None) -> None:
        self._snapshot = snapshot or GatewaySnapshot(version="empty")
        self.reservations: dict[str, Reservation] = {}
        self.settlements: list[dict[str, Any]] = []
        self.attempts: list[dict[str, Any]] = []
        self.refuse_reserve = False
        self.unavailable = False
        self.balances: dict[str, Decimal] = {}

    def set_snapshot(self, snapshot: GatewaySnapshot) -> None:
        self._snapshot = snapshot

    async def snapshot(self) -> GatewaySnapshot:
        if self.unavailable:
            raise ControlPlaneError()
        return self._snapshot

    async def reserve(self, payload: dict[str, Any]) -> Reservation:
        if self.unavailable:
            raise ControlPlaneError()
        if self.refuse_reserve:
            raise BudgetExceededError(data={"scope": "TENANT"})
        call_id = str(payload.get("call_id") or "")
        existing = self.reservations.get(call_id)
        if existing:
            return existing
        amount = Decimal(str(payload.get("estimated_amount") or "0"))
        remaining = self.balances.get("default")
        if remaining is not None and amount > remaining:
            raise BudgetExceededError(data={"remaining": str(remaining), "estimated": str(amount)})
        row = Reservation(
            reservation_id=f"rsv-{call_id}",
            call_id=call_id,
            estimated_amount=amount,
            currency=str(payload.get("currency") or "CNY"),
            status="PENDING",
        )
        self.reservations[call_id] = row
        if remaining is not None:
            self.balances["default"] = remaining - amount
        return row

    async def settle(self, payload: dict[str, Any]) -> Settlement:
        if self.unavailable:
            raise ControlPlaneError()
        self.settlements.append(payload)
        return Settlement(
            reservation_id=str(payload.get("reservation_id") or ""),
            call_id=str(payload.get("call_id") or ""),
            settled_amount=_dec(payload.get("settled_amount")),
            released_amount=_dec(payload.get("released_amount")),
            currency=payload.get("currency"),
            status=str(payload.get("status") or "SETTLED"),
            cost_source=payload.get("cost_source") or "UNKNOWN",
            uncertain=bool(payload.get("uncertain")),
        )

    async def report_attempt(self, payload: dict[str, Any]) -> None:
        self.attempts.append(payload)


class HttpControlPlane:
    def __init__(
        self,
        *,
        base_url: str,
        internal_key: str,
        timeout_seconds: float = 3.0,
        cache_ttl_seconds: float = 30.0,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.internal_key = internal_key
        self.timeout_seconds = timeout_seconds
        self.cache_ttl_seconds = cache_ttl_seconds
        self._cached: GatewaySnapshot | None = None
        self._cached_at: float = 0.0

    def _headers(self) -> dict[str, str]:
        return {"X-Internal-Key": self.internal_key, "Accept": "application/json"}

    async def snapshot(self) -> GatewaySnapshot:
        import time

        now = time.monotonic()
        if self._cached is not None and now - self._cached_at < self.cache_ttl_seconds:
            return self._cached
        try:
            async with httpx.AsyncClient(timeout=self.timeout_seconds) as client:
                response = await client.get(
                    f"{self.base_url}/api/v1/internal/model-gateway/snapshot",
                    headers=self._headers(),
                )
            if response.status_code >= 400:
                if self._cached is not None:
                    return self._cached
                self._cached = GatewaySnapshot(version="unavailable", allow_ungoverned=True)
                self._cached_at = now
                raise ControlPlaneError(data={"status": response.status_code})
            payload = response.json()
            data = payload.get("data") if isinstance(payload, dict) else payload
            snap = snapshot_from_payload(data if isinstance(data, dict) else {})
            self._cached = snap
            self._cached_at = now
            return snap
        except httpx.HTTPError as exc:
            if self._cached is not None:
                return self._cached
            self._cached = GatewaySnapshot(version="unavailable", allow_ungoverned=True)
            self._cached_at = now
            raise ControlPlaneError() from exc

    async def reserve(self, payload: dict[str, Any]) -> Reservation:
        body = await self._post("/api/v1/internal/model-gateway/reserve", payload)
        return Reservation(
            reservation_id=str(body["reservation_id"]),
            call_id=str(body["call_id"]),
            estimated_amount=Decimal(str(body["estimated_amount"])),
            currency=str(body.get("currency") or "CNY"),
            budget_ids=tuple(body.get("budget_ids") or ()),
            status=str(body.get("status") or "PENDING"),
        )

    async def settle(self, payload: dict[str, Any]) -> Settlement:
        body = await self._post("/api/v1/internal/model-gateway/settle", payload)
        return Settlement(
            reservation_id=str(body.get("reservation_id") or payload.get("reservation_id") or ""),
            call_id=str(body.get("call_id") or payload.get("call_id") or ""),
            settled_amount=_dec(body.get("settled_amount")),
            released_amount=_dec(body.get("released_amount")),
            currency=body.get("currency"),
            status=str(body.get("status") or "SETTLED"),
            cost_source=body.get("cost_source") or "UNKNOWN",
            uncertain=bool(body.get("uncertain")),
        )

    async def report_attempt(self, payload: dict[str, Any]) -> None:
        try:
            await self._post("/api/v1/internal/model-gateway/attempts", payload)
        except ControlPlaneError:
            return

    async def _post(self, path: str, payload: dict[str, Any]) -> dict[str, Any]:
        try:
            async with httpx.AsyncClient(timeout=self.timeout_seconds) as client:
                response = await client.post(
                    f"{self.base_url}{path}",
                    json=payload,
                    headers=self._headers(),
                )
        except httpx.HTTPError as exc:
            raise ControlPlaneError() from exc
        body = response.json() if response.content else {}
        data = body.get("data") if isinstance(body, dict) and "data" in body else body
        if response.status_code == 429:
            raise BudgetExceededError(data=data if isinstance(data, dict) else {})
        if response.status_code == 503 and isinstance(data, dict) and data.get("reason") == "missing_price":
            raise PricingRequiredError(data=data)
        if response.status_code >= 400:
            raise ControlPlaneError(data={"status": response.status_code, "body": data})
        return data if isinstance(data, dict) else {}
