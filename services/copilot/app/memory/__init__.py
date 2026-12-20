"""V20 自动记忆提取。不替代 V17 任务记忆或 V18 上下文装配。"""

from app.memory.scheduler import schedule_memory_extraction

__all__ = ["schedule_memory_extraction"]
