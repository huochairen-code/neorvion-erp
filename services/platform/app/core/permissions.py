"""平台权限码。角色只是默认集合，显式 JSON 可收窄。"""

ADMIN_PERMISSIONS = (
    "platform:access",
    "data:read",
    "data:sync",
    "eval:run",
    "eval:experiment",
    "eval:sensitive:read",
    "eval:ci:read",
    "eval:ci:gate",
    "trace:io:read",
    "risk:manage",
    "audit:read",
    "grant:manage",
    "model:read",
    "model:manage",
)

VIEWER_PERMISSIONS = (
    "platform:access",
    "data:read",
    "audit:read",
    "model:read",
)

SENSITIVE_PERMISSIONS = frozenset({"eval:sensitive:read", "trace:io:read"})


def permissions_for(role: str, stored: list[str] | None) -> list[str]:
    if stored:
        return list(stored)
    if role == "ADMIN":
        return list(ADMIN_PERMISSIONS)
    if role == "VIEWER":
        return list(VIEWER_PERMISSIONS)
    return []
