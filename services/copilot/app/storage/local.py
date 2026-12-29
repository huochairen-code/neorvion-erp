"""本地磁盘 Storage Provider。路径相对存储根，禁止目录穿越。"""

from __future__ import annotations

import logging
from pathlib import Path

from app.core.exceptions import AppError
from app.storage.base import StorageMetadata, StorageProvider
from app.storage.keys import assert_tenant_object_key

logger = logging.getLogger(__name__)


class LocalStorageProvider(StorageProvider):
    def __init__(self, root: Path, *, tenant_id: int) -> None:
        self._root = root.resolve()
        self._root.mkdir(parents=True, exist_ok=True)
        self._tenant_id = tenant_id

    def upload(self, object_key: str, data: bytes, *, content_type: str = "") -> None:
        del content_type
        path = self._resolve(object_key)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)

    def download(self, object_key: str) -> bytes:
        path = self._resolve(object_key)
        if not path.is_file():
            raise AppError("素材文件不存在或已被清理", code=40491, status_code=404)
        return path.read_bytes()

    def delete(self, object_key: str) -> None:
        path = self._resolve(object_key)
        if path.is_file():
            path.unlink()

    def exists(self, object_key: str) -> bool:
        return self._resolve(object_key).is_file()

    def get_metadata(self, object_key: str) -> StorageMetadata:
        path = self._resolve(object_key)
        if not path.is_file():
            return StorageMetadata(content_type="", size=0, exists=False)
        suffix = path.suffix.lower()
        mime = {
            ".png": "image/png",
            ".jpg": "image/jpeg",
            ".jpeg": "image/jpeg",
            ".webp": "image/webp",
        }.get(suffix, "application/octet-stream")
        return StorageMetadata(content_type=mime, size=path.stat().st_size, exists=True)

    def resolve_local_path(self, object_key: str) -> Path | None:
        path = self._resolve(object_key)
        if not path.is_file():
            raise AppError("素材文件不存在或已被清理", code=40491, status_code=404)
        return path

    def _resolve(self, object_key: str) -> Path:
        assert_tenant_object_key(object_key, self._tenant_id)
        resolved = (self._root / object_key).resolve()
        if not resolved.is_relative_to(self._root):
            raise AppError("非法存储路径", code=40093, status_code=400)
        return resolved
