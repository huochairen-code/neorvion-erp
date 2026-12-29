from __future__ import annotations

from typing import Any
from urllib.parse import urljoin

import httpx

from app.core.config import settings
from app.images.provider import ImageProvider
from app.images.types import (
    EditSubmit,
    GenerationSubmit,
    ImageCandidate,
    ImageProviderError,
    ProviderTaskStatus,
    ProviderTaskView,
    SubmissionOutcome,
    SubmitResult,
)

_CONTENT_SAFETY = {"IPInfringementSuspect", "DataInspectionFailed", "DataInspectionFailed.Content"}


def _status(raw: str | None) -> ProviderTaskStatus:
    value = (raw or "").upper()
    try:
        return ProviderTaskStatus(value)
    except ValueError:
        return ProviderTaskStatus.UNKNOWN


class DashScopeImageProvider(ImageProvider):
    """wan2.6-t2i 原生异步接口：创建任务 + GET /tasks/{id}。"""

    def __init__(
        self,
        *,
        api_key: str | None = None,
        base_url: str | None = None,
        timeout: float = 20.0,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self._api_key = (api_key if api_key is not None else settings.resolved_image_api_key()).strip()
        self._base = (base_url or settings.image_base_url).rstrip("/") + "/"
        self._client = httpx.AsyncClient(
            timeout=httpx.Timeout(timeout, connect=min(8.0, timeout)),
            transport=transport,
            trust_env=False,
        )

    async def aclose(self) -> None:
        await self._client.aclose()

    def _headers(self, *, async_enable: bool = False) -> dict[str, str]:
        if not self._api_key:
            raise ImageProviderError("未配置 IMAGE_API_KEY 或 DASHSCOPE_API_KEY", code="MissingApiKey")
        headers = {
            "Authorization": f"Bearer {self._api_key}",
            "Content-Type": "application/json",
        }
        if async_enable:
            headers["X-DashScope-Async"] = "enable"
        return headers

    def _url(self, path: str) -> str:
        return urljoin(self._base, path.lstrip("/"))

    async def submit_generation(self, request: GenerationSubmit) -> SubmitResult:
        payload: dict[str, Any] = {
            "model": request.model,
            "input": {
                "messages": [
                    {
                        "role": "user",
                        "content": [{"text": request.prompt}],
                    }
                ]
            },
            "parameters": {
                "size": request.size,
                "n": request.n,
                "prompt_extend": request.prompt_extend,
                "watermark": request.watermark,
                "negative_prompt": request.negative_prompt,
            },
        }
        if request.seed is not None:
            payload["parameters"]["seed"] = request.seed
        return await self._post_async(payload)

    async def submit_edit(self, request: EditSubmit) -> SubmitResult:
        content: list[dict[str, str]] = [{"text": request.prompt}]
        for image in request.images:
            content.append({"image": image})
        payload: dict[str, Any] = {
            "model": request.model,
            "input": {"messages": [{"role": "user", "content": content}]},
            "parameters": {
                "size": request.size,
                "n": request.n,
                "prompt_extend": request.prompt_extend,
                "watermark": request.watermark,
                "negative_prompt": request.negative_prompt,
                "enable_interleave": False,
            },
        }
        if request.seed is not None:
            payload["parameters"]["seed"] = request.seed
        return await self._post_async(payload, timeout=max(60.0, settings.image_timeout_seconds))

    async def _post_async(self, payload: dict[str, Any], *, timeout: float | None = None) -> SubmitResult:
        try:
            response = await self._client.post(
                self._url("services/aigc/image-generation/generation"),
                headers=self._headers(async_enable=True),
                json=payload,
                timeout=timeout,
            )
        except httpx.ConnectTimeout as exc:
            raise ImageProviderError(
                "连接图像服务超时，尚未确认是否提交成功",
                code="ConnectTimeout",
                retryable=True,
            ) from exc
        except httpx.ReadTimeout as exc:
            raise ImageProviderError(
                "提交图像任务超时，无法确认供应商是否已受理",
                code="ReadTimeout",
                unknown_submission=True,
            ) from exc
        except httpx.HTTPError as exc:
            raise ImageProviderError(
                "提交图像任务网络异常，无法确认供应商是否已受理",
                code="NetworkError",
                unknown_submission=True,
            ) from exc
        body = _json(response)
        request_id = str(body.get("request_id") or "") or None
        if response.status_code >= 500:
            return SubmitResult(
                outcome=SubmissionOutcome.UNKNOWN,
                request_id=request_id,
                error_code=str(body.get("code") or "ServerError"),
                error_message=str(body.get("message") or "图像服务暂时不可用"),
            )
        if response.status_code == 429:
            return SubmitResult(
                outcome=SubmissionOutcome.REJECTED,
                request_id=request_id,
                error_code="Throttling",
                error_message=str(body.get("message") or "供应商限流，请稍后重试"),
            )
        if response.status_code >= 400 or body.get("code"):
            code = str(body.get("code") or f"HTTP{response.status_code}")
            message = str(body.get("message") or "图像服务拒绝请求")
            if code in _CONTENT_SAFETY or "DataInspection" in code:
                message = f"内容安全未通过：{message}"
            return SubmitResult(
                outcome=SubmissionOutcome.REJECTED,
                request_id=request_id,
                error_code=code,
                error_message=message,
            )
        output = body.get("output") if isinstance(body.get("output"), dict) else {}
        task_id = str(output.get("task_id") or "").strip()
        if not task_id:
            return SubmitResult(
                outcome=SubmissionOutcome.UNKNOWN,
                request_id=request_id,
                error_code="MissingTaskId",
                error_message="供应商未返回 task_id，不能确认是否已计费",
            )
        return SubmitResult(
            outcome=SubmissionOutcome.ACCEPTED,
            provider_task_id=task_id,
            provider_status=_status(str(output.get("task_status") or "PENDING")),
            request_id=request_id,
        )

    async def get_task(self, provider_task_id: str) -> ProviderTaskView:
        task_id = provider_task_id.strip()
        if not task_id or "/" in task_id or ".." in task_id:
            raise ImageProviderError("供应商任务 ID 无效", code="InvalidTaskId")
        try:
            response = await self._client.get(
                self._url(f"tasks/{task_id}"),
                headers=self._headers(),
            )
        except httpx.HTTPError as exc:
            raise ImageProviderError("查询图像任务失败", code="PollError", retryable=True) from exc
        body = _json(response)
        request_id = str(body.get("request_id") or "") or None
        output = body.get("output") if isinstance(body.get("output"), dict) else {}
        status = _status(str(output.get("task_status") or body.get("code") or "UNKNOWN"))
        error_code = str(output.get("code") or body.get("code") or "") or None
        error_message = str(output.get("message") or body.get("message") or "") or None
        if error_code in _CONTENT_SAFETY or (error_code and "DataInspection" in error_code):
            error_message = f"内容安全未通过：{error_message or error_code}"
        usage = body.get("usage") if isinstance(body.get("usage"), dict) else {}
        return ProviderTaskView(
            provider_task_id=str(output.get("task_id") or task_id),
            status=status,
            request_id=request_id,
            images=_images(output),
            error_code=error_code,
            error_message=error_message,
            usage={key: value for key, value in usage.items() if key != "request_id"},
            finished=bool(output.get("finished")) or status
            in {ProviderTaskStatus.SUCCEEDED, ProviderTaskStatus.FAILED, ProviderTaskStatus.CANCELED},
        )


def _json(response: httpx.Response) -> dict[str, Any]:
    try:
        payload = response.json()
    except ValueError:
        return {"code": f"HTTP{response.status_code}", "message": response.text[:300]}
    return payload if isinstance(payload, dict) else {"message": str(payload)}


def _images(output: dict[str, Any]) -> tuple[ImageCandidate, ...]:
    items: list[ImageCandidate] = []
    choices = output.get("choices")
    if isinstance(choices, list):
        for index, choice in enumerate(choices):
            if not isinstance(choice, dict):
                continue
            message = choice.get("message") if isinstance(choice.get("message"), dict) else {}
            content = message.get("content") if isinstance(message.get("content"), list) else []
            url = None
            for block in content:
                if isinstance(block, dict) and block.get("image"):
                    url = str(block["image"])
                    break
            items.append(ImageCandidate(index=index, url=url))
    results = output.get("results")
    if isinstance(results, list) and not items:
        for index, row in enumerate(results):
            if not isinstance(row, dict):
                continue
            items.append(
                ImageCandidate(
                    index=index,
                    url=str(row["url"]) if row.get("url") else None,
                    actual_prompt=str(row["actual_prompt"]) if row.get("actual_prompt") else None,
                    error_code=str(row["code"]) if row.get("code") else None,
                    error_message=str(row["message"]) if row.get("message") else None,
                )
            )
    return tuple(items)
