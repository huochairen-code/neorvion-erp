"""工具循环与无进展检测。

指纹只用工具名 + 规范化业务参数，忽略 request_id / timestamp 等噪声。
分页、临时故障重试、结果变化后的再查询不会被当成死循环。
达到阈值后停止，不允许无限重新规划。
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field
from typing import Any

from app.harness.errors import CODE_LOOP, stop_error

_NOISE_KEYS = frozenset(
    {
        "request_id",
        "client_request_id",
        "trace_id",
        "timestamp",
        "ts",
        "nonce",
        "call_id",
        "tool_call_id",
        "idempotency_key",
        "message_id",
        "event_id",
    }
)


@dataclass(slots=True)
class LoopVerdict:
    triggered: bool
    kind: str | None = None
    fingerprint: str | None = None
    summary: str | None = None


@dataclass(slots=True)
class LoopDetector:
    """记录本 Run 的工具指纹。恢复时从 usage.loop 续上，避免重启后从头再转。"""

    max_identical: int = 3
    max_cycle_repeats: int = 2
    max_no_progress: int = 3
    max_replan: int = 0
    replan_count: int = 0
    fingerprints: list[str] = field(default_factory=list)
    result_digests: list[str] = field(default_factory=list)
    no_progress: int = 0
    last_kind: str | None = None

    def fingerprint(self, tool_name: str, arguments: Any) -> str:
        canonical = canonicalize_tool_args(arguments)
        return f"{tool_name}:{canonical}"

    def preview(self, tool_name: str, arguments: Any) -> LoopVerdict:
        """调用前检查：若再执行一次就会构成循环，则拒绝。"""
        fp = self.fingerprint(tool_name, arguments)
        identical = 1
        for item in reversed(self.fingerprints):
            if item != fp:
                break
            identical += 1
        if identical >= self.max_identical:
            return LoopVerdict(
                True,
                "identical_tool",
                fp,
                _safe_summary(tool_name, arguments),
            )
        cycle = self._cycle_if_appended(fp)
        if cycle:
            return LoopVerdict(True, "periodic_cycle", fp, _safe_summary(tool_name, arguments))
        return LoopVerdict(False, fingerprint=fp)

    def observe(
        self,
        tool_name: str,
        arguments: Any,
        *,
        succeeded: bool,
        result_digest: str | None,
        retryable_failure: bool = False,
    ) -> LoopVerdict:
        """调用后记账。可重试失败计入重试，不计入无进展循环。"""
        fp = self.fingerprint(tool_name, arguments)
        digest = result_digest or ("error" if not succeeded else "ok")
        self.fingerprints.append(fp)
        if len(self.fingerprints) > 32:
            self.fingerprints = self.fingerprints[-32:]
        if retryable_failure:
            self.result_digests.append(digest)
            if len(self.result_digests) > 32:
                self.result_digests = self.result_digests[-32:]
            return LoopVerdict(False, fingerprint=fp)
        identical = 0
        for item in reversed(self.fingerprints):
            if item != fp:
                break
            identical += 1
        if identical >= self.max_identical:
            self.last_kind = "identical_tool"
            return LoopVerdict(True, "identical_tool", fp, _safe_summary(tool_name, arguments))
        if self._cycle_detected():
            self.last_kind = "periodic_cycle"
            return LoopVerdict(True, "periodic_cycle", fp, _safe_summary(tool_name, arguments))
        progressed = True
        if self.result_digests and self.result_digests[-1] == digest and self.fingerprints[-2:] == [fp, fp]:
            progressed = False
        self.result_digests.append(digest)
        if len(self.result_digests) > 32:
            self.result_digests = self.result_digests[-32:]
        if progressed:
            self.no_progress = 0
        else:
            self.no_progress += 1
            if self.no_progress >= self.max_no_progress:
                self.last_kind = "no_progress"
                return LoopVerdict(True, "no_progress", fp, _safe_summary(tool_name, arguments))
        return LoopVerdict(False, fingerprint=fp)

    def raise_if_triggered(self, verdict: LoopVerdict) -> None:
        if not verdict.triggered:
            return
        raise stop_error(
            "LOOP_DETECTED",
            code=CODE_LOOP,
            status_code=429,
            data={
                "loop_kind": verdict.kind,
                "tool_summary": verdict.summary,
                "fingerprint": (verdict.fingerprint or "")[:180],
                "replan_count": self.replan_count,
                "max_replan": self.max_replan,
            },
        )

    def snapshot(self) -> dict[str, Any]:
        return {
            "fingerprints": list(self.fingerprints),
            "result_digests": list(self.result_digests),
            "no_progress": self.no_progress,
            "replan_count": self.replan_count,
            "last_kind": self.last_kind,
        }

    def restore(self, payload: dict[str, Any] | None) -> None:
        if not isinstance(payload, dict):
            return
        fps = payload.get("fingerprints")
        if isinstance(fps, list):
            self.fingerprints = [str(item) for item in fps if item][-32:]
        digests = payload.get("result_digests")
        if isinstance(digests, list):
            self.result_digests = [str(item) for item in digests if item][-32:]
        self.no_progress = int(payload.get("no_progress") or 0)
        self.replan_count = int(payload.get("replan_count") or 0)
        kind = payload.get("last_kind")
        self.last_kind = str(kind) if kind else None

    def _cycle_detected(self) -> bool:
        history = self.fingerprints
        if len(history) < 4:
            return False
        a, b, c, d = history[-4:]
        return a == c and b == d and a != b

    def _cycle_if_appended(self, fp: str) -> bool:
        history = [*self.fingerprints, fp]
        if len(history) < 4:
            return False
        a, b, c, d = history[-4:]
        repeats = 0
        if a == c and b == d and a != b:
            repeats = 1
        return repeats >= 1 and self.max_cycle_repeats <= 2 and a == c


def canonicalize_tool_args(arguments: Any) -> str:
    parsed: Any = arguments
    if isinstance(arguments, str):
        try:
            parsed = json.loads(arguments or "{}")
        except json.JSONDecodeError:
            parsed = {"_raw": arguments[:500]}
    stripped = _strip_noise(parsed)
    encoded = json.dumps(stripped, ensure_ascii=False, sort_keys=True, separators=(",", ":"), default=str)
    return encoded[:2000]


def digest_result(payload: Any) -> str:
    encoded = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"), default=str)
    return hashlib.sha256(encoded.encode("utf-8")).hexdigest()[:16]


def _strip_noise(value: Any) -> Any:
    if isinstance(value, dict):
        cleaned = {}
        for key, item in value.items():
            if str(key).lower() in _NOISE_KEYS:
                continue
            cleaned[str(key)] = _strip_noise(item)
        return cleaned
    if isinstance(value, list):
        return [_strip_noise(item) for item in value]
    return value


def _safe_summary(tool_name: str, arguments: Any) -> str:
    canonical = canonicalize_tool_args(arguments)
    if len(canonical) > 180:
        canonical = canonical[:177] + "..."
    return f"{tool_name} {canonical}"
