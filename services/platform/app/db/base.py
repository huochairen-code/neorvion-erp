from sqlalchemy.orm import DeclarativeBase


class Base(DeclarativeBase):
    """Platform SQLAlchemy 2.0 声明式基类。本库跨租户，不使用 TenantSession。"""
