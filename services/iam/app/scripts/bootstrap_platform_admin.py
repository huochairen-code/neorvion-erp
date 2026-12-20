"""引导平台超级管理员。密码只从环境变量读取，禁止写日志。

已存在的账户默认不提升、不复活。只有显式 IAM_BOOTSTRAP_ALLOW_PROMOTE=true
且账户当前为 ACTIVE 时才允许提权。
"""

from sqlalchemy import select

from app.core.config import settings
from app.core.security import hash_password
from app.db.session import SessionLocal
from app.models.user import PlatformRole, User, UserStatus


def main() -> None:
    email = (settings.bootstrap_admin_email or "").strip().lower()
    password = settings.bootstrap_admin_password
    if not email or not password:
        print("skip bootstrap: IAM_BOOTSTRAP_ADMIN_EMAIL / IAM_BOOTSTRAP_ADMIN_PASSWORD 未配置")
        return
    session = SessionLocal()
    try:
        existing = session.scalars(select(User).where(User.email == email)).first()
        if existing is not None:
            if not settings.bootstrap_allow_promote:
                print(
                    f"skip bootstrap: {email} 已存在，未提升。"
                    "如需一次性提权请设置 IAM_BOOTSTRAP_ALLOW_PROMOTE=true"
                )
                return
            if existing.status != UserStatus.ACTIVE.value:
                print(f"skip bootstrap: {email} 已禁用，拒绝静默复活")
                return
            changed = False
            if not existing.is_platform_admin:
                existing.is_platform_admin = True
                changed = True
            if existing.platform_role != PlatformRole.ADMIN.value:
                existing.platform_role = PlatformRole.ADMIN.value
                changed = True
            if changed:
                session.commit()
                print(f"promoted existing ACTIVE user to platform admin: {email}")
            else:
                print(f"platform admin already exists: {email}")
            return
        session.add(
            User(
                email=email,
                password_hash=hash_password(password),
                display_name="Platform Admin",
                status=UserStatus.ACTIVE.value,
                is_platform_admin=True,
                platform_role=PlatformRole.ADMIN.value,
            )
        )
        session.commit()
        print(f"created platform admin: {email}")
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()


if __name__ == "__main__":
    main()
