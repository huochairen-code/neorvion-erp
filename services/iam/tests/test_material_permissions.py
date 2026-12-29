from app.core.permissions import PERMISSION_CATALOG, PermissionCode, _READ_CODES


def test_material_permissions_are_in_catalog_and_viewer_template() -> None:
    codes = {item[0] for item in PERMISSION_CATALOG}
    assert PermissionCode.COPILOT_MATERIAL_READ in codes
    assert PermissionCode.COPILOT_MATERIAL_UPLOAD in codes
    assert PermissionCode.COPILOT_MATERIAL_UPDATE in codes
    assert PermissionCode.COPILOT_MATERIAL_DELETE in codes
    assert PermissionCode.COPILOT_CREATIVE_READ in codes
    assert PermissionCode.COPILOT_CREATIVE_GENERATE in codes
    assert PermissionCode.COPILOT_CREATIVE_EDIT in codes
    assert PermissionCode.COPILOT_ADVERTISING_READ in codes
    assert PermissionCode.COPILOT_ADVERTISING_CREATE in codes
    assert PermissionCode.COPILOT_ADVERTISING_UPDATE in codes
    assert PermissionCode.COPILOT_MATERIAL_READ in _READ_CODES
    assert PermissionCode.COPILOT_CREATIVE_READ in _READ_CODES
    assert PermissionCode.COPILOT_ADVERTISING_READ in _READ_CODES
