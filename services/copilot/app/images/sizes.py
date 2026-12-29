from __future__ import annotations

from app.core.exceptions import AppError

# 官方推荐分辨率。总像素约束按文档 [1280*1280, 1440*1440]，宽高比 [1:4, 4:1]。
WAN26_PRESETS: tuple[tuple[str, str], ...] = (
    ("1:1", "1280*1280"),
    ("3:4", "1104*1472"),
    ("4:3", "1472*1104"),
    ("9:16", "960*1696"),
    ("16:9", "1696*960"),
)

_ALLOWED_SIZES = {item[1] for item in WAN26_PRESETS}
_MIN_PIXELS = 1280 * 1280
_MAX_PIXELS = 1440 * 1440
_PROMPT_MAX = 2100
_NEGATIVE_MAX = 500


def parse_size(size: str) -> tuple[int, int]:
    cleaned = (size or "").strip().replace("x", "*").replace("×", "*")
    parts = cleaned.split("*")
    if len(parts) != 2:
        raise AppError("图片尺寸格式必须为 宽*高", code=40071, status_code=400)
    try:
        width, height = int(parts[0]), int(parts[1])
    except ValueError as exc:
        raise AppError("图片尺寸必须是整数", code=40071, status_code=400) from exc
    if width <= 0 or height <= 0:
        raise AppError("图片尺寸无效", code=40071, status_code=400)
    return width, height


def validate_generation_params(
    *,
    prompt: str,
    negative_prompt: str,
    size: str,
    n: int,
    seed: int | None,
) -> tuple[str, str, str, int]:
    text = (prompt or "").strip()
    if not text:
        raise AppError("请填写正向提示词", code=40070, status_code=400)
    if len(text) > _PROMPT_MAX:
        raise AppError(f"正向提示词不能超过 {_PROMPT_MAX} 个字符", code=40070, status_code=400)
    negative = (negative_prompt or "").strip()
    if len(negative) > _NEGATIVE_MAX:
        raise AppError(f"反向提示词不能超过 {_NEGATIVE_MAX} 个字符", code=40070, status_code=400)
    if n < 1 or n > 4:
        raise AppError("生成数量只能是 1 到 4 张", code=40072, status_code=400)
    width, height = parse_size(size)
    formatted = f"{width}*{height}"
    if formatted not in _ALLOWED_SIZES:
        pixels = width * height
        ratio = width / height
        if pixels < _MIN_PIXELS or pixels > _MAX_PIXELS or ratio < 0.25 or ratio > 4:
            raise AppError(
                "当前仅支持万相 2.6 推荐尺寸：1280*1280、1104*1472、1472*1104、960*1696、1696*960",
                code=40071,
                status_code=400,
            )
    if seed is not None and not (0 <= seed <= 2_147_483_647):
        raise AppError("随机种子超出范围", code=40073, status_code=400)
    return text, negative, formatted, n


WAN26_EDIT_SIZES: tuple[tuple[str, str], ...] = (
    ("1K", "1K"),
    ("2K", "2K"),
)
_EDIT_PROMPT_MAX = 2000
_EDIT_ALLOWED_SIZES = {item[1] for item in WAN26_EDIT_SIZES}


def validate_edit_params(
    *,
    prompt: str,
    negative_prompt: str,
    size: str,
    n: int,
    seed: int | None,
    input_count: int,
) -> tuple[str, str, str, int]:
    text = (prompt or "").strip()
    if not text:
        raise AppError("请填写编辑指令", code=40070, status_code=400)
    if len(text) > _EDIT_PROMPT_MAX:
        raise AppError(f"编辑指令不能超过 {_EDIT_PROMPT_MAX} 个字符", code=40070, status_code=400)
    negative = (negative_prompt or "").strip()
    if len(negative) > _NEGATIVE_MAX:
        raise AppError(f"反向提示词不能超过 {_NEGATIVE_MAX} 个字符", code=40070, status_code=400)
    if n < 1 or n > 4:
        raise AppError("生成数量只能是 1 到 4 张", code=40072, status_code=400)
    if input_count < 1 or input_count > 4:
        raise AppError("图片编辑需要 1 到 4 张参考图", code=40078, status_code=400)
    formatted = (size or "1K").strip().upper().replace(" ", "")
    if formatted not in _EDIT_ALLOWED_SIZES:
        raise AppError("当前图片编辑仅支持输出档位 1K 或 2K", code=40071, status_code=400)
    if seed is not None and not (0 <= seed <= 2_147_483_647):
        raise AppError("随机种子超出范围", code=40073, status_code=400)
    return text, negative, formatted, n


def edit_capabilities(model: str) -> dict[str, object]:
    return {
        "model": model,
        "sizes": [{"ratio": label, "size": size} for label, size in WAN26_EDIT_SIZES],
        "n_min": 1,
        "n_max": 4,
        "input_min": 1,
        "input_max": 4,
        "max_input_bytes": 10 * 1024 * 1024,
        "min_edge": 240,
        "max_edge": 8000,
        "prompt_max": _EDIT_PROMPT_MAX,
        "negative_prompt_max": _NEGATIVE_MAX,
        "prompt_extend_default": True,
        "watermark_default": False,
        "enable_interleave": False,
        "note": "普通图片编辑模式。快捷指令只是 Prompt 模板，不保证精确局部编辑。",
    }


def generation_capabilities(model: str) -> dict[str, object]:
    return {
        "provider": "dashscope",
        "model": model,
        "sizes": [{"ratio": ratio, "size": size} for ratio, size in WAN26_PRESETS],
        "n_min": 1,
        "n_max": 4,
        "prompt_max": _PROMPT_MAX,
        "negative_prompt_max": _NEGATIVE_MAX,
        "prompt_extend_default": True,
        "watermark_default": False,
        "async": True,
        "progress": False,
        "note": "按张计费。没有供应商进度百分比，前端只展示阶段状态。",
    }
