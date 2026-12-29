from __future__ import annotations

from datetime import datetime
from typing import Any

from pydantic import BaseModel, Field

from app.schemas.creative import CreativeTaskOut


class AdvertisingPlan(BaseModel):
    product_summary: str = ""
    selling_points: list[str] = Field(default_factory=list)
    headline: str = ""
    primary_text: str = ""
    description: str = ""
    cta: str = ""
    keywords: list[str] = Field(default_factory=list)
    image_prompt: str = ""
    negative_prompt: str = ""
    warnings: list[str] = Field(default_factory=list)


class AdvertisingProjectIn(BaseModel):
    name: str | None = None
    source_type: str = "MANUAL"
    erp_product_id: int | None = None
    erp_sku_id: int | None = None
    product_name: str = ""
    description: str = ""
    selling_points: str = ""
    audience: str = ""
    extra: str = ""
    platform: str = "CUSTOM"
    market: str = "US"
    language: str = "en"
    style: str = "lifestyle"
    form: str = "product_ad"
    extra_requirements: str = ""
    source_material_ids: list[int] = Field(default_factory=list, max_length=4)
    image_ratio: str = "1:1"
    image_size: str | None = None
    image_n: int = 1
    prompt_extend: bool = True
    watermark: bool = False


class AdvertisingPlanPatch(BaseModel):
    headline: str | None = None
    primary_text: str | None = None
    description: str | None = None
    cta: str | None = None
    selling_points: list[str] | None = None
    keywords: list[str] | None = None
    image_prompt: str | None = None
    negative_prompt: str | None = None
    source_material_ids: list[int] | None = Field(default=None, max_length=4)
    image_ratio: str | None = None
    image_size: str | None = None
    image_n: int | None = None
    prompt_extend: bool | None = None
    watermark: bool | None = None


class AdvertisingPlanRequest(BaseModel):
    refresh_product: bool = False
    source_material_ids: list[int] | None = Field(default=None, max_length=4)


class AdvertisingRevisionOut(BaseModel):
    id: int
    project_id: int
    revision_index: int
    plan: AdvertisingPlan
    plan_source: str
    source_material_ids: list[int] = Field(default_factory=list)
    image_size: str
    image_ratio: str
    image_n: int
    prompt_extend: bool
    watermark: bool
    creative_task_id: int | None
    llm_model: str | None
    llm_usage: dict[str, Any] = Field(default_factory=dict)
    warnings: list[str] = Field(default_factory=list)
    confirmed_at: datetime | None
    created_at: datetime
    creative_task: CreativeTaskOut | None = None


class AdvertisingProjectOut(BaseModel):
    id: int
    name: str
    source_type: str
    erp_product_id: int | None
    erp_sku_id: int | None
    product_snapshot: dict[str, Any]
    platform: str
    market: str
    language: str
    style: str
    form: str
    extra_requirements: str
    parameters: dict[str, Any]
    status: str
    current_revision_id: int | None
    error_code: str | None
    error_message: str | None
    trace_id: str | None
    created_at: datetime
    updated_at: datetime
    current_revision: AdvertisingRevisionOut | None = None
    revisions: list[AdvertisingRevisionOut] = Field(default_factory=list)


class AdvertisingListOut(BaseModel):
    items: list[AdvertisingProjectOut]
    total: int
    page: int
    page_size: int


class AdvertisingOptionsOut(BaseModel):
    platforms: list[dict[str, str]]
    markets: list[dict[str, str]]
    languages: list[dict[str, str]]
    styles: list[dict[str, str]]
    forms: list[dict[str, str]]
    note: str
