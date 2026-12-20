from app.evaluation.prompt import build_rag_messages
from app.memory.client import empty_memory_result, memory_system_text
from neorvion_memory.dto import MemoryItem, MemoryQueryResult


def test_memory_failure_does_not_change_rag_evidence() -> None:
    hits = [
        {
            "chunk_id": 1,
            "document_id": 9,
            "filename": "faq.md",
            "content": "退货需要原包装。",
            "page_no": 1,
            "heading": "售后",
            "version": 1,
        }
    ]
    degraded = empty_memory_result("memory_unavailable")
    prompt = build_rag_messages("如何退货", hits, [], memory_text=None)
    assert prompt.prompt_chunk_ids == [1]
    assert all("【知识库摘录】" in item["content"] or item["role"] != "system" or "企业知识库助手" in item["content"] for item in prompt.messages)
    assert degraded.degraded is True
    assert degraded.items == []


def test_memory_is_injected_in_separate_system_section() -> None:
    hits = [
        {
            "chunk_id": 2,
            "document_id": 9,
            "filename": "faq.md",
            "content": "退货需要原包装。",
            "page_no": 1,
            "heading": "售后",
            "version": 1,
        }
    ]
    text = memory_system_text(
        [
            MemoryItem(
                memory_id=5,
                memory_key="copilot.response.language",
                memory_type="USER_PREFERENCE",
                content="默认使用中文",
                scope="USER_SHARED",
                source_service="copilot",
                version=1,
            )
        ]
    )
    prompt = build_rag_messages("如何退货", hits, [], memory_text=text)
    system = [item["content"] for item in prompt.messages if item["role"] == "system"]
    assert any("默认使用中文" in item for item in system)
    assert any("【知识库摘录】" in item for item in system)
    assert prompt.extra["memory_used"] is True


def test_query_result_dto_defaults() -> None:
    result = MemoryQueryResult()
    assert result.items == []
    assert result.degraded is False
