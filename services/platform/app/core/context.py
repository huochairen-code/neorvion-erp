from contextvars import ContextVar

current_user_id: ContextVar[int | None] = ContextVar("current_user_id", default=None)
current_platform_role: ContextVar[str | None] = ContextVar("current_platform_role", default=None)


def get_current_user_id() -> int | None:
    return current_user_id.get()


def get_current_platform_role() -> str | None:
    return current_platform_role.get()


def set_platform_context(*, user_id: int | None, platform_role: str | None) -> None:
    current_user_id.set(user_id)
    current_platform_role.set(platform_role)
