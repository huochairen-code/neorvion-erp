from app.services.experiment_config import (
    COMBO_WARNING,
    REPLAY_FORBIDDEN,
    detect_kind,
    estimate_budget,
    over_budget,
    prompt_hash,
    reject_replay_for_kind,
    stable_hash,
    unsupported_rag_keys,
    validate_prompt_purpose,
    variant_snapshot,
)


def test_single_variable_is_not_combo() -> None:
    baseline = {"model": {"model": "deepseek-chat"}, "prompt": {}, "rag": {}}
    variant = {"model": {"model": "deepseek-flash"}, "prompt": {}, "rag": {}}
    assert detect_kind(baseline, [variant]) == "MODEL"
    assert detect_kind(baseline, [variant]) != "MIXED"


def test_combo_variables_warn() -> None:
    baseline = {"model": {"model": "a"}, "prompt": {"prompt_hash": "1"}, "rag": {}}
    variant = {"model": {"model": "b"}, "prompt": {"prompt_hash": "2"}, "rag": {}}
    assert detect_kind(baseline, [variant]) == "MIXED"
    assert "独立产生了改善" in COMBO_WARNING


def test_replay_cannot_prove_new_model_or_prompt() -> None:
    assert reject_replay_for_kind("MODEL", "REPLAY") == REPLAY_FORBIDDEN
    assert reject_replay_for_kind("PROMPT", "MOCK") == REPLAY_FORBIDDEN
    assert reject_replay_for_kind("RAG", "REPLAY") is None
    assert reject_replay_for_kind("MODEL", "LIVE") is None


def test_chunk_size_cannot_be_faked_by_request() -> None:
    found = unsupported_rag_keys({"chunk_size": 800, "strategy": "HYBRID"})
    assert "chunk_size" in found
    assert "query_rewrite" in unsupported_rag_keys({"query_rewrite": True})
    assert unsupported_rag_keys({"strategy": "HYBRID", "top_k": 5}) == {}


def test_prompt_purpose_bound_to_service() -> None:
    assert validate_prompt_purpose("INTENT", "copilot")
    assert validate_prompt_purpose("AGENT_ANSWER", "knowledge")
    assert validate_prompt_purpose("RAG_GENERATION", "copilot")
    assert validate_prompt_purpose("AGENT_ANSWER", "copilot") is None
    assert validate_prompt_purpose("RAG_GENERATION", "knowledge") is None


def test_prompt_hash_changes_with_content() -> None:
    left = prompt_hash("你是助手", purpose="AGENT_ANSWER")
    right = prompt_hash("你是更严格的助手", purpose="AGENT_ANSWER")
    assert left != right
    assert left == prompt_hash("你是助手", purpose="AGENT_ANSWER")


def test_config_hash_is_stable() -> None:
    snap = variant_snapshot({"model": {"model": "m1", "temperature": 0.2}, "prompt": {}, "rag": {"top_k": 5}})
    assert stable_hash(snap) == stable_hash(variant_snapshot({"model": {"temperature": 0.2, "model": "m1"}, "rag": {"top_k": 5}, "prompt": {}}))


def test_budget_limits() -> None:
    estimated = estimate_budget(samples=10, repeats=2, variants=3, tokens_per_sample=800)
    assert estimated["estimated_model_calls"] == 60
    assert over_budget(estimated, token_budget=1000, max_samples=20, samples=10)
    assert over_budget(estimated, token_budget=100000, max_samples=5, samples=10)
    assert over_budget(estimated, token_budget=100000, max_samples=20, samples=10) is None


def test_variant_snapshot_does_not_store_api_key() -> None:
    snap = variant_snapshot(
        {
            "model": {"model": "m1", "api_key": "secret"},
            "prompt": {"prompt_content": "hello", "prompt_hash": "abc"},
            "rag": {"strategy": "HYBRID"},
        }
    )
    assert "api_key" not in (snap.get("model") or {})
    assert snap["prompt"]["prompt_hash"] == "abc"
