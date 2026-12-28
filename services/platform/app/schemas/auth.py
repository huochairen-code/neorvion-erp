from pydantic import BaseModel, ConfigDict


class PlatformPrincipal(BaseModel):
    user_id: int
    email: str
    display_name: str
    platform_role: str
    is_platform_admin: bool
    status: str
    permissions: list[str] = []
    tenant_scope: list[int] | None = None
    session_id: str = ""
    service_id: str = ""

    @property
    def is_admin(self) -> bool:
        return self.platform_role == "ADMIN"

    @property
    def is_ci(self) -> bool:
        return self.platform_role == "CI"

    @property
    def is_viewer(self) -> bool:
        return self.platform_role in {"ADMIN", "VIEWER", "CI"}

    def can(self, code: str) -> bool:
        return code in self.permissions

    @property
    def can_view_sensitive(self) -> bool:
        return self.can("eval:sensitive:read") or self.can("trace:io:read")


class TenantOut(BaseModel):
    id: int
    name: str
    code: str
    status: str


class UserOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    email: str
    display_name: str
    status: str
    platform_role: str = "NONE"
    is_platform_admin: bool = False
    must_change_password: bool = False
    platform_tenant_scope: list[int] | None = None
    platform_permissions: list[str] | None = None


class RoleUpdate(BaseModel):
    platform_role: str
