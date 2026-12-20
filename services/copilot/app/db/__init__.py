"""数据库会话、基类与混入。

不要在这里导入 session / isolation。`from app.db.base import Base` 会先执行本文件；
若此处再拉 session，会在 models 映射完成前冻住空的隔离登记表。
"""
