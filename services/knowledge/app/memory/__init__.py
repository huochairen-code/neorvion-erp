"""Knowledge 通过共享 Memory Client 访问 Copilot 承载的统一记忆服务。"""

from app.memory.client import get_memory_client, memory_system_text

__all__ = ["get_memory_client", "memory_system_text"]
