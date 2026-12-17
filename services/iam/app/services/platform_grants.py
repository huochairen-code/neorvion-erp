"""平台级角色授权。与租户 RBAC 分离，避免租户管理员自提权进入 Platform。"""

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.exceptions import AppError
from app.models.user import PlatformRole, User, UserStatus
from app.schemas.auth import UserOut
from app.services.snapshots import SnapshotService


class PlatformGrantService:
    def __init__(self, session: Session) -> None:
        self.session = session

    def identity(self, user_id: int) -> UserOut:
        user = self.session.get(User, user_id)
        if user is None:
            raise AppError("用户不存在", code=40420, status_code=404)
        return UserOut.model_validate(user)

    def list_users(self, q: str | None = None) -> list[UserOut]:
        stmt = select(User).order_by(User.id.asc())
        if q and q.strip():
            like = f"%{q.strip()}%"
            stmt = stmt.where(User.email.like(like) | User.display_name.like(like))
        return [UserOut.model_validate(row) for row in self.session.scalars(stmt).all()]

    def set_role(self, *, actor: User | None, user_id: int, platform_role: str) -> UserOut:
        """设置平台角色，并同步 is_platform_admin。

        输入：操作者（可空，内部密钥调用时为空）、目标用户、NONE/VIEWER/ADMIN。
        输出：更新后的 UserOut。
        原因：Platform 只认 platform_role；IAM 存量接口仍看 is_platform_admin。
        """
        role = platform_role.strip().upper()
        if role not in {item.value for item in PlatformRole}:
            raise AppError("平台角色无效", code=40042, status_code=400)
        user = self.session.get(User, user_id)
        if user is None:
            raise AppError("用户不存在", code=40420, status_code=404)
        if actor is not None and actor.id == user.id and role != PlatformRole.ADMIN.value:
            raise AppError("不能取消当前登录平台管理员的平台权限", code=40041, status_code=400)
        if user.platform_role == PlatformRole.ADMIN.value and role != PlatformRole.ADMIN.value:
            remaining = self.session.scalar(
                select(func.count())
                .select_from(User)
                .where(
                    User.platform_role == PlatformRole.ADMIN.value,
                    User.status == UserStatus.ACTIVE.value,
                    User.id != user.id,
                )
            )
            if not remaining:
                raise AppError("至少保留一名平台管理员", code=40043, status_code=400)
        user.platform_role = role
        user.is_platform_admin = role == PlatformRole.ADMIN.value
        self.session.commit()
        SnapshotService(self.session).refresh_user(user.id)
        return UserOut.model_validate(user)
