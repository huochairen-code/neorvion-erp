from tests.helpers.auth_api import auth_header, register_and_login


def test_ordinary_user_cannot_access_platform_grants(client) -> None:
    token, _user_id = register_and_login(client, "tenant-member-platform@example.com", "Member")
    denied = client.get("/api/v1/platform-grants", headers=auth_header(token))
    assert denied.status_code == 403
    me = client.get("/api/v1/auth/me", headers=auth_header(token))
    assert me.status_code == 200
    assert me.json()["data"]["platform_role"] == "NONE"
    assert me.json()["data"]["is_platform_admin"] is False
