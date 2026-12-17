from pydantic import BaseModel, ConfigDict


class PlatformPrincipal(BaseModel):
    user_id: int
    email: str
    display_name: str
    platform_role: str
    is_platform_admin: bool
    status: str

    @property
    def is_admin(self) -> bool:
        return self.platform_role == "ADMIN"

    @property
    def is_viewer(self) -> bool:
        return self.platform_role in {"ADMIN", "VIEWER"}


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


class RoleUpdate(BaseModel):
    platform_role: str
