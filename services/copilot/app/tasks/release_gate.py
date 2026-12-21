"""本地回归门禁命令。不连接生产发布流水线。

用法：
  python -m app.tasks.release_gate --catalog
  python -m app.tasks.release_gate --fail-demo
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from app.evaluation.metrics import evaluate_case
from app.evaluation.release_gate import evaluate_release_gate, gate_from_case_metrics


def _catalog() -> list[dict]:
    source = Path(__file__).resolve().parents[2] / "evals" / "v24_regression.json"
    return json.loads(source.read_text(encoding="utf-8"))


def _run_catalog() -> list[dict]:
    rows = []
    for case in _catalog():
        fixture = (case.get("scenario_config") or {}).get("replay_result") or {}
        outcome, metrics, _assertions = evaluate_case(case, fixture)
        rows.append(
            {
                "case_key": case["external_key"],
                "task_outcome": outcome,
                "metrics": metrics,
                "status": case.get("status"),
            }
        )
    return rows


def main() -> int:
    parser = argparse.ArgumentParser(description="V24 本地回归门禁")
    parser.add_argument("--catalog", action="store_true", help="对 V24 回归目录做确定性回放")
    parser.add_argument("--fail-demo", action="store_true", help="注入一条核心失败以验证门禁会 FAIL")
    args = parser.parse_args()
    rows = _run_catalog()
    if args.fail_demo:
        for row in rows:
            if row["case_key"] == "v24-rank-max-order":
                row["task_outcome"] = "TASK_FAILED"
        gate = evaluate_release_gate(
            baseline=_run_catalog(),
            candidate=rows,
            baseline_kind="REPLAY",
            candidate_kind="REPLAY",
        )
    else:
        gate = gate_from_case_metrics(rows, execution_kind="REPLAY")
    print(json.dumps({"gate": gate, "cases": [{"case_key": r["case_key"], "task_outcome": r["task_outcome"]} for r in rows]}, ensure_ascii=False, indent=2))
    status = gate.get("status")
    if status == "PASS":
        return 0
    if status == "FAIL":
        return 2
    return 3


if __name__ == "__main__":
    raise SystemExit(main())
