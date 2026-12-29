from neorvion_db import RegistryError, build_registry

from app.db.base import Base
import app.models  # noqa: F401

REGISTRY = build_registry(Base, {})
_registered = {row.table_name for row in REGISTRY.registrations()}
if (
    "copilot_conversations" not in _registered
    or "copilot_skills" not in _registered
    or "copilot_materials" not in _registered
    or "copilot_creative_tasks" not in _registered
):
    raise RegistryError(
        "隔离登记缺少 copilot_conversations / copilot_skills / copilot_materials / copilot_creative_tasks，"
        "通常是 app.db 在模型映射完成前冻住了空登记表"
    )
