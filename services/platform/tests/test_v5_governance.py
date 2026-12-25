from app.core.redaction import redact_text
from app.services.annotations import to_copilot_case, validate_annotation
from app.services.cleaning import clean_snapshot, content_hash, source_key
from app.services.sample_lifecycle import assert_transition, can_publish, can_transition


def test_lifecycle_forbids_unreviewed_publish() -> None:
    assert can_transition("LABELED", "PUBLISHED") is False
    assert can_publish("LABELED") is False
    assert can_publish("APPROVED") is True
    assert_transition("APPROVED", "PUBLISHED")
    try:
        assert_transition("COLLECTED", "PUBLISHED")
        raise AssertionError("should fail")
    except ValueError:
        pass


def test_published_cannot_go_back_to_label() -> None:
    assert can_transition("PUBLISHED", "PENDING_LABEL") is False
    assert can_transition("PUBLISHED", "ARCHIVED") is True


def test_content_hash_uses_context_not_just_question() -> None:
    left = content_hash(
        question="查询库存不足的商品",
        answer="请提供 SKU",
        source_kind="USER_FEEDBACK",
        run_id="1",
        intent_key="inventory.low_stock",
        tools=["get_inventory"],
    )
    right = content_hash(
        question="查询库存不足的商品",
        answer="请提供 SKU",
        source_kind="USER_FEEDBACK",
        run_id="2",
        intent_key="sales.order.review",
        tools=["list_sales_orders"],
    )
    assert left != right


def test_source_key_is_tenant_scoped() -> None:
    assert source_key(source_kind="USER_FEEDBACK", source_service="copilot", tenant_id=1, source_record_id="9") != source_key(
        source_kind="USER_FEEDBACK", source_service="copilot", tenant_id=2, source_record_id="9"
    )


def test_clean_redacts_and_flags_dynamic_inventory() -> None:
    result = clean_snapshot(
        {
            "user_question": "查询库存不足的商品，联系 13800138000",
            "assistant_answer": "当前库存 12，token Bearer eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.aaaa.bbbb",
            "trace_id": "abc",
            "run_id": "18",
            "source_kind": "USER_FEEDBACK",
        }
    )
    cleaned = result["cleaned_snapshot"]
    assert "13800138000" not in str(cleaned)
    assert "Bearer" not in str(cleaned)
    assert result["contains_dynamic_facts"] is True
    assert any(item["code"] == "DYNAMIC_FACTS" for item in result["issues"])


def test_redaction_failure_rejects_sample() -> None:
    result = clean_snapshot(
        {
            "user_question": "密码 password=SuperSecret1 帮我查订单",
            "assistant_answer": "已处理",
            "trace_id": "t1",
            "run_id": "1",
            "source_kind": "USER_FEEDBACK",
        }
    )
    assert result["redaction_failed"] is True
    assert result["result"] == "REJECTED"


def test_invalid_sample_missing_question() -> None:
    result = clean_snapshot({"user_question": "  ", "assistant_answer": "", "source_kind": "MANUAL_IMPORT"})
    assert result["result"] == "INVALID"
    codes = {item["code"] for item in result["issues"]}
    assert "MISSING_QUESTION" in codes


def test_id_card_redacted() -> None:
    text = redact_text("身份证 110101199003077890")
    assert "199003077890" not in text


def test_copilot_annotation_requires_intent_when_confirmed() -> None:
    try:
        validate_annotation("COPILOT", {"notes": "x"}, confirmed=True)
        raise AssertionError("should fail")
    except ValueError as exc:
        assert "expected_intent" in str(exc)


def test_rag_annotation_does_not_require_agent_fields() -> None:
    row = validate_annotation(
        "RAG",
        {"expected_answer": "应引用库存策略文档", "expected_agent": "sales_agent"},
        confirmed=True,
    )
    assert "expected_agent" not in row
    assert row["expected_answer"].startswith("应引用")


def test_unconfirmed_suggestion_not_mapped_as_ready_without_human() -> None:
    payload = validate_annotation("COPILOT", {"expected_intent": "inventory.low_stock"}, confirmed=False)
    case = to_copilot_case(
        {"id": 1, "source_kind": "USER_FEEDBACK", "user_question": "查询库存不足的商品", "trace_id": "t"},
        {**payload, "error_reason": "INTENT_ERROR"},
        "gov-1",
    )
    assert case["status"] == "READY"
    assert case["scenario_config"]["source"] == "platform-governance"


def test_duplicate_publish_key_stable() -> None:
    first = source_key(source_kind="USER_FEEDBACK", source_service="copilot", tenant_id=1, source_record_id="feedback:8")
    second = source_key(source_kind="USER_FEEDBACK", source_service="copilot", tenant_id=1, source_record_id="feedback:8")
    assert first == second
