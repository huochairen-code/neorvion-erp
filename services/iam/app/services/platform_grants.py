"""平台级角色授权。与租户 RBAC 分离，避免租户管理员自提权进入 Platform。"""

import logging

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.exceptions import AppError
from app.models.user import PlatformRole, User, UserStatus
from app.schemas.auth import UserOut
from app.services.session import SessionService
from app.services.snapshots import SnapshotService

logger = logging.getLogger(__name__)


class PlatformGrantService:
    def __init__(self, session: Session) -> None:
        self.session = session

    def identity(self, user_id: int) -> UserOut:
        user = self.session.get(User, user_id)
        if user is None:
            raise AppError("用户不存在", code=40420, status_code=404)
        return UserOut.model_validate(user)

    def authorize(
        self,
        user_id: int,
        *,
        sid: str | None = None,
        token_version: int | None = None,
    ) -> UserOut:
        """Platform 实时授权。必须核验会话、token 版本和强制改密。"""
        user = self.session.get(User, user_id)
        if user is None:
            raise AppError("用户不存在", code=40420, status_code=404)
        if user.status != UserStatus.ACTIVE.value:
            raise AppError("账号已被禁用", code=40300, status_code=403)
        if user.must_change_password:
            raise AppError("需要先修改密码", code=40321, status_code=403)
        if not sid:
            raise AppError("登录已失效，请重新登录", code=40104, status_code=401)
        SessionService(self.session).require_active(user_id=user_id, public_id=sid)
        current = SnapshotService(self.session).token_version(user_id)
        if token_version is not None and int(token_version) != int(current):
            raise AppError("登录已失效，请重新登录", code=40104, status_code=401)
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
        if actor is None:
            raise AppError("平台授权变更必须提供操作者", code=40332, status_code=403)
        if actor.status != UserStatus.ACTIVE.value or actor.platform_role != PlatformRole.ADMIN.value:
            raise AppError("操作者没有平台授权权限", code=40340, status_code=403)
        if actor.id == user.id and role != PlatformRole.ADMIN.value:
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
        old_role = user.platform_role
        user.platform_role = role
        user.is_platform_admin = role == PlatformRole.ADMIN.value
        self.session.commit()
        SnapshotService(self.session).refresh_user(user.id)
        logger.info(
            "platform grant updated actor=%s user=%s old=%s new=%s",
            actor.id,
            user.id,
            old_role,
            role,
        )
        return UserOut.model_validate(user)
