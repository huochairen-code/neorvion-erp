"""可替换的素材存储接口。数据库只保存 object_key，不保存绝对路径或供应商临时 URL。"""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class StorageMetadata:
    content_type: str
    size: int
    exists: bool


class StorageProvider(ABC):
    """上传、下载、删除、存在性与元数据。后续 COS / OSS / S3 实现同一接口。"""

    @abstractmethod
    def upload(self, object_key: str, data: bytes, *, content_type: str = "") -> None:
        raise NotImplementedError

    @abstractmethod
    def download(self, object_key: str) -> bytes:
        raise NotImplementedError

    @abstractmethod
    def delete(self, object_key: str) -> None:
        raise NotImplementedError

    @abstractmethod
    def exists(self, object_key: str) -> bool:
        raise NotImplementedError

    @abstractmethod
    def get_metadata(self, object_key: str) -> StorageMetadata:
        raise NotImplementedError

    def resolve_local_path(self, object_key: str) -> Path | None:
        """本地实现返回磁盘路径供 FileResponse；对象存储返回 None。"""
        del object_key
        return None
