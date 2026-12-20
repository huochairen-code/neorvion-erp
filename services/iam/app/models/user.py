from datetime import datetime
from enum import StrEnum
from typing import TYPE_CHECKING

from sqlalchemy import JSON, BigInteger, Boolean, DateTime, String, false
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base
from app.db.mixins import TimestampMixin

if TYPE_CHECKING:
    from app.models.tenant import TenantMember


class UserStatus(StrEnum):
    ACTIVE = "ACTIVE"
    DISABLED = "DISABLED"


class PlatformRole(StrEnum):
    """平台级角色。与租户 OWNER/ADMIN 分离，不能凭租户管理员身份进入 Platform。"""

    NONE = "NONE"
    VIEWER = "VIEWER"
    ADMIN = "ADMIN"


class User(TimestampMixin, Base):
    """全局用户身份。不含 tenant_id，一个用户后续可加入多个租户。"""

    __tablename__ = "users"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    email: Mapped[str] = mapped_column(String(255), unique=True, nullable=False)
    password_hash: Mapped[str] = mapped_column(String(255), nullable=False)
    display_name: Mapped[str] = mapped_column(String(64), nullable=False)
    status: Mapped[str] = mapped_column(
        String(16),
        nullable=False,
        server_default=UserStatus.ACTIVE.value,
    )
    last_login_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    # 管理员代建账号时为 True。明文临时密码只在创建响应里出现一次，库里只有哈希。
    must_change_password: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        server_default=false(),
    )
    # 平台超级管理员。租户 OWNER/ADMIN 不能把自己写成平台管理员。
    is_platform_admin: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        server_default=false(),
    )
    # 平台中台角色。ADMIN 与 is_platform_admin 保持同步；VIEWER 只能只读访问 Platform。
    platform_role: Mapped[str] = mapped_column(
        String(16),
        nullable=False,
        server_default=PlatformRole.NONE.value,
    )
    # None 表示全部 ACTIVE 租户；空列表表示无权；显式 ID 列表表示授权范围。
    platform_tenant_scope: Mapped[list[int] | None] = mapped_column(JSON, nullable=True)
    # None 表示按角色默认权限；空列表表示仅能登录后被拒绝敏感操作。
    platform_permissions: Mapped[list[str] | None] = mapped_column(JSON, nullable=True)
    # 一个用户可加入多个租户；关系行在 tenant_members，不要在本表写死 tenant_id。
    memberships: Mapped[list["TenantMember"]] = relationship(back_populates="user")
