from app.clients.jaeger import jaeger_tenant_id, parse_jaeger_spans
from app.services.observability import _percentile, _service_breakdown


def test_system_p95_is_pooled_not_average_of_service_p95() -> None:
    """系统 P95 必须来自全部 duration 池，不能对各服务 P95 再取平均。"""
    pooled = [10, 20, 30, 40, 50, 60, 70, 80, 90, 1000]
    copilot = [10, 20, 30, 40, 50]
    knowledge = [60, 70, 80, 90, 1000]
    system_p95 = _percentile(sorted(pooled), 95)
    averaged = (_percentile(copilot, 95) + _percentile(knowledge, 95)) / 2
    assert system_p95 == 1000
    assert averaged != system_p95


def test_missing_percentile_is_none_not_zero() -> None:
    assert _percentile([], 95) is None


def test_service_breakdown_keeps_local_percentile_note() -> None:
    rows = [
        type("Row", (), {"source_service": "copilot", "duration_ms": 10, "status": "SUCCEEDED"})(),
        type("Row", (), {"source_service": "copilot", "duration_ms": 20, "status": "FAILED"})(),
        type("Row", (), {"source_service": "knowledge", "duration_ms": 100, "status": "SUCCEEDED"})(),
    ]
    items = {item["source_service"]: item for item in _service_breakdown(rows)}
    assert items["copilot"]["request_count"] == 2
    assert items["copilot"]["error_rate"] == 0.5
    assert "不能平均" in items["copilot"]["note"]


def test_jaeger_parser_redacts_sql_and_reads_tenant() -> None:
    payload = {
        "data": [
            {
                "processes": {"p1": {"serviceName": "copilot"}},
                "spans": [
                    {
                        "spanID": "abc",
                        "operationName": "copilot.tool.list_sales_orders",
                        "processID": "p1",
                        "startTime": 1_700_000_000_000_000,
                        "duration": 12_000,
                        "references": [{"refType": "CHILD_OF", "spanID": "parent"}],
                        "tags": [
                            {"key": "tenant.id", "value": 7},
                            {"key": "neorvion.tool_name", "value": "list_sales_orders"},
                            {"key": "db.statement", "value": "select * from orders"},
                            {"key": "authorization", "value": "Bearer secret"},
                            {"key": "otel.status_code", "value": "ERROR"},
                        ],
                    }
                ],
            }
        ]
    }
    spans = parse_jaeger_spans(payload)
    assert len(spans) == 1
    assert spans[0]["parent_span_id"] == "parent"
    assert spans[0]["service_name"] == "copilot"
    assert spans[0]["status"] == "ERROR"
    assert spans[0]["tool_name"] == "list_sales_orders"
    assert "db.statement" not in (spans[0]["attributes"] or {})
    assert "authorization" not in (spans[0]["attributes"] or {})
    assert jaeger_tenant_id(spans) == 7


def test_jaeger_empty_payload_is_not_an_error() -> None:
    assert parse_jaeger_spans(None) == []
    assert parse_jaeger_spans({}) == []
    assert jaeger_tenant_id([]) is None


def test_foreign_tenant_would_be_hidden() -> None:
    """详情页用 span 上的 tenant.id 与授权范围比对；本测试只验证读取口径。"""
    spans = [{"attributes": {"tenant.id": 9}}]
    assert jaeger_tenant_id(spans) == 9
    authorized = {7}
    assert jaeger_tenant_id(spans) not in authorized
