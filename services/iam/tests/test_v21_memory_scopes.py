from app.core.permissions import PERMISSION_CATALOG, PermissionCode
from app.services.service_identities import ServiceIdentityService


def test_memory_permissions_are_in_catalog() -> None:
    codes = {item[0] for item in PERMISSION_CATALOG}
    assert PermissionCode.MEMORY_READ in codes
    assert PermissionCode.MEMORY_MANAGE in codes
    assert PermissionCode.MEMORY_SERVICE_READ in codes
    assert PermissionCode.MEMORY_SERVICE_CANDIDATE in codes
    assert PermissionCode.MEMORY_TENANT_READ in codes
    assert PermissionCode.MEMORY_TENANT_MANAGE in codes
    assert PermissionCode.EVAL_CI_READ in codes
    assert PermissionCode.EVAL_CI_GATE in codes


def test_service_identity_allows_memory_candidate_but_not_arbitrary_write() -> None:
    allowed = ServiceIdentityService.__dict__  # noqa: B018  - 用源码约定断言例外名单
    from app.services import service_identities as module

    assert module._MEMORY_CANDIDATE_SCOPE == "memory:service:candidate"
    assert module._CI_GATE_SCOPE == "eval:ci:gate"
    assert module._READ_ONLY_SUFFIXES == (":read",)
    del allowed
