from __future__ import annotations



def test_internal_memory_requires_auth(client) -> None:
    response = client.post("/api/v1/internal/memory/query", json={"limit": 1}, headers={"X-Tenant-ID": "7"})
    assert response.status_code == 401
    assert response.json()["code"] == 40100


def test_internal_memory_requires_user_token(client) -> None:
    response = client.post(
        "/api/v1/internal/memory/query",
        json={"limit": 1},
        headers={"Authorization": "Bearer svc", "X-Tenant-ID": "7"},
    )
    assert response.status_code == 401
    assert response.json()["code"] == 40100


def test_user_memories_api_still_rejects_unauthenticated(client) -> None:
    response = client.get("/api/v1/memories", headers={"X-Tenant-ID": "7"})
    assert response.status_code == 401


def test_share_endpoints_exist(client) -> None:
    spec = client.get("/openapi.json").json()
    paths = spec["paths"]
    assert "/api/v1/internal/memory/query" in paths
    assert "/api/v1/internal/memory/candidates" in paths
    assert "/api/v1/memories/{memory_id}/share" in paths
    assert "/api/v1/memories/grants" in paths
    assert "/api/v1/memories/tenant" in paths
