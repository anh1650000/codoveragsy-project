"""Đánh giá hệ thống V2: Stress Test V1 vs V2, Retrieval Metrics, E2E Before/After và Pareto Frontier."""

from __future__ import annotations

import argparse
import csv
import json
import sys
import time
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.agent.graph import build_contract_audit_graph, make_initial_state
from app.agent.nodes import AgentConfig
from app.core.config import get_setting
from app.extraction.extractor import (
    ExtractionError,
    extract_fields,
    extract_party_fields,
    extract_retry_fields,
    extract_terms_fields,
)
from app.extraction.schema import AuditItem, FieldStatus, RawExtraction, VerifiedField
from app.guardrails.citation_verifier import EXTRACTION_FIELD_NAMES, CitationVerifier
from app.guardrails.conflict_detector import CrossClauseConflictDetector
from app.llm.client import get_llm_client, get_llm_temperature, get_llm_timeout_seconds
from app.parsing.document_parser import parse_document
from app.retrieval.context_router import HybridContextRouter, compute_retrieval_recall, estimate_tokens
from scripts.eval_metrics import (
    STRESS_THRESHOLDS,
    build_stress_dataset,
    classify_field_result,
    compute_document_metrics,
    compute_field_metrics,
    evaluate_stress_cases,
    percentile_nearest_rank,
)
from scripts.eval_runner import (
    DEV_CONTRACTS_DIR,
    DEV_GT_DIR,
    EVAL_ROOT_DIR,
    TEST_CONTRACTS_DIR,
    TEST_GT_DIR,
    _slug,
    collect_metadata,
    load_dataset_entries,
    load_real_contract_entries,
)
from scripts.plot_v2_comparison import (
    plot_pareto_frontier,
    plot_real_contracts_v1_vs_v2,
    plot_retrieval_reduction_recall,
    plot_stress_v1_vs_v2,
    plot_v1_vs_v2_e2e_comparison,
)

LONG_CONTRACTS_DIR = ROOT / "data" / "test_long" / "contracts"
LONG_GT_DIR = ROOT / "data" / "test_long" / "ground_truth"
V1_BASELINE_DIR = EVAL_ROOT_DIR / "eval_v1_baseline"
V2_CACHE_DIR = EVAL_ROOT_DIR / "cache_v2"
V2_OUT_DIR = EVAL_ROOT_DIR / "eval_v2_comparison"

# Tập con đại diện 12 hồ sơ cho qwen3.5:9b (Phương án 8B): 6 test_unseen + 6 test_long.
PARETO_9B_FILES: frozenset[str] = frozenset(
    {
        "test_002.pdf",
        "test_005.pdf",
        "test_008.pdf",
        "test_011.pdf",
        "test_014.pdf",
        "test_017.pdf",
        "long_001.pdf",
        "long_002.pdf",
        "long_003.pdf",
        "long_004.pdf",
        "long_007.pdf",
        "long_008.pdf",
    }
)


def load_long_entries() -> list[dict[str, Any]]:
    """Nạp 8 hợp đồng dài trong data/test_long/."""
    entries: list[dict[str, Any]] = []
    if not LONG_CONTRACTS_DIR.is_dir() or not LONG_GT_DIR.is_dir():
        return entries
    for path in sorted(LONG_CONTRACTS_DIR.glob("*.pdf")):
        gt_path = LONG_GT_DIR / f"{path.name}.json"
        if not gt_path.is_file():
            continue
        truth = json.loads(gt_path.read_text(encoding="utf-8"))
        entries.append(
            {
                "split": "test_long",
                "file": path.name,
                "contract_path": path,
                "gt_path": gt_path,
                "truth": truth,
            }
        )
    return entries


def _parse_rate_from_csv_cell(cell: str | None) -> float:
    """Trích tỷ lệ thực [0.0..1.0] từ chuỗi 'k/n (pct% ...)' trong stress_summary.csv."""
    if not cell:
        return 0.0
    head = cell.strip().split(" ", 1)[0]
    if "/" in head:
        k_str, n_str = head.split("/", 1)
        k, n = int(k_str), int(n_str)
        return (k / n) if n > 0 else 0.0
    return float(cell)


def run_stress_comparison(out_dir: Path) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """So sánh Stress Test Verifier V1 (từ baseline) vs V2 trên toàn bộ 1.827 ca."""
    all_entries = load_dataset_entries("all")
    parsed_docs = {e["file"]: parse_document(e["contract_path"]) for e in all_entries}
    truth_entries = [e["truth"] for e in all_entries]
    stress_cases = build_stress_dataset(truth_entries, parsed_docs, seed=42)

    v2_eval = evaluate_stress_cases(stress_cases, parsed_docs, thresholds=STRESS_THRESHOLDS)
    v2_by_thr = v2_eval["by_threshold"]

    v1_rows_by_thr: dict[int, dict[str, str]] = {}
    v1_stress_csv = V1_BASELINE_DIR / "stress_summary.csv"
    if v1_stress_csv.is_file():
        with v1_stress_csv.open("r", encoding="utf-8-sig") as f:
            for row in csv.DictReader(f):
                v1_rows_by_thr[int(row["threshold"])] = row

    comparison_rows: list[dict[str, Any]] = []
    for thr in STRESS_THRESHOLDS:
        v2_row = v2_by_thr[str(thr)]
        v1_row = v1_rows_by_thr.get(thr, {})
        bt = v2_row["by_corruption_type"]
        comparison_rows.append(
            {
                "threshold": thr,
                "v1_overall_recall": _parse_rate_from_csv_cell(v1_row.get("overall_corruption_recall")),
                "v2_overall_recall": v2_row["overall_corruption_recall"]["rate"],
                "v1_semantic_recall": _parse_rate_from_csv_cell(v1_row.get("semantic_and_structural_recall")),
                "v2_semantic_recall": v2_row["semantic_and_structural_recall"]["rate"],
                "v1_control_fp": _parse_rate_from_csv_cell(v1_row.get("control_false_positive")),
                "v2_control_fp": v2_row["control_false_positive_rate"]["rate"],
                "v1_truncated_quote": _parse_rate_from_csv_cell(v1_row.get("truncated_quote")),
                "v2_truncated_quote": bt["truncated_quote"]["rate"],
                "v1_wrong_value_1digit": _parse_rate_from_csv_cell(v1_row.get("wrong_value_1digit")),
                "v2_wrong_value_1digit": bt["wrong_value_1digit"]["rate"],
                "v1_fabricated_quote": _parse_rate_from_csv_cell(v1_row.get("fabricated_quote")),
                "v2_fabricated_quote": bt["fabricated_quote"]["rate"],
                "v1_wrong_value_other_doc": _parse_rate_from_csv_cell(v1_row.get("wrong_value_other_doc")),
                "v2_wrong_value_other_doc": bt["wrong_value_other_doc"]["rate"],
            }
        )

    csv_path = out_dir / "stress_v1_vs_v2.csv"
    with csv_path.open("w", newline="", encoding="utf-8-sig") as f:
        writer = csv.DictWriter(f, fieldnames=list(comparison_rows[0].keys()))
        writer.writeheader()
        writer.writerows(comparison_rows)

    row_85 = next(r for r in comparison_rows if r["threshold"] == 85)
    v1_85 = {
        "semantic_recall": row_85["v1_semantic_recall"],
        "truncated_quote": row_85["v1_truncated_quote"],
        "wrong_value_1digit": row_85["v1_wrong_value_1digit"],
        "fabricated_quote": row_85["v1_fabricated_quote"],
        "wrong_value_other_doc": row_85["v1_wrong_value_other_doc"],
        "control_fp": row_85["v1_control_fp"],
    }
    v2_85 = {
        "semantic_recall": row_85["v2_semantic_recall"],
        "truncated_quote": row_85["v2_truncated_quote"],
        "wrong_value_1digit": row_85["v2_wrong_value_1digit"],
        "fabricated_quote": row_85["v2_fabricated_quote"],
        "wrong_value_other_doc": row_85["v2_wrong_value_other_doc"],
        "control_fp": row_85["v2_control_fp"],
    }
    plot_stress_v1_vs_v2(v1_85, v2_85, out_dir / "charts" / "01_stress_v1_vs_v2.png")
    return comparison_rows, row_85


def run_retrieval_metrics(out_dir: Path) -> list[dict[str, Any]]:
    """Đo Context Reduction (%) và Retrieval Recall@K không cần gọi LLM."""
    router = HybridContextRouter()
    groups = [
        ("dev", "DEV (12)", load_dataset_entries("dev")),
        ("test", "TEST (18)", load_dataset_entries("test")),
        ("test_long", "TEST_LONG (8)", load_long_entries()),
        ("real", "REAL (10)", load_real_contract_entries()),
    ]
    rows: list[dict[str, Any]] = []
    for split_key, split_label, entries in groups:
        orig_list: list[int] = []
        party_tok_list: list[int] = []
        terms_tok_list: list[int] = []
        party_red_list: list[float] = []
        terms_red_list: list[float] = []
        hits_sum = 0
        total_sum = 0
        valid_docs = 0

        for entry in entries:
            try:
                chunks = parse_document(entry["contract_path"])
            except ValueError:
                continue
            valid_docs += 1
            p_ctx, t_ctx = router.route_both(chunks)
            orig_list.append(p_ctx.original_tokens)
            party_tok_list.append(p_ctx.routed_tokens)
            terms_tok_list.append(t_ctx.routed_tokens)
            party_red_list.append(p_ctx.reduction_pct)
            terms_red_list.append(t_ctx.reduction_pct)

            truth = entry.get("truth")
            if truth and truth.get("gold_quotes"):
                hits, total, _ = compute_retrieval_recall(
                    chunks,
                    p_ctx.selected_chunk_ids,
                    t_ctx.selected_chunk_ids,
                    truth["gold_quotes"],
                )
                hits_sum += hits
                total_sum += total

        recall_pct = round((hits_sum / total_sum) * 100.0, 2) if total_sum > 0 else None
        rows.append(
            {
                "split": split_key,
                "split_label": split_label,
                "n_docs": valid_docs,
                "avg_original_tokens": round(sum(orig_list) / max(1, len(orig_list)), 1),
                "avg_party_tokens": round(sum(party_tok_list) / max(1, len(party_tok_list)), 1),
                "party_reduction_pct": round(sum(party_red_list) / max(1, len(party_red_list)), 2),
                "avg_terms_tokens": round(sum(terms_tok_list) / max(1, len(terms_tok_list)), 1),
                "terms_reduction_pct": round(sum(terms_red_list) / max(1, len(terms_red_list)), 2),
                "retrieval_recall_hits": hits_sum,
                "retrieval_recall_total": total_sum,
                "retrieval_recall_pct": recall_pct,
            }
        )

    csv_path = out_dir / "retrieval_metrics.csv"
    with csv_path.open("w", newline="", encoding="utf-8-sig") as f:
        writer = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
        writer.writeheader()
        writer.writerows(rows)

    plot_retrieval_reduction_recall(rows, out_dir / "charts" / "02_retrieval_reduction_recall.png")
    return rows


def _run_graph_cached(
    *,
    cache_tag: str,
    entry: dict[str, Any],
    model: str,
    config: AgentConfig,
    num_ctx: int = 4096,
    temperature: float = 0.0,
    disable_thinking: bool = False,
    force: bool = False,
) -> dict[str, Any]:
    """Chạy đồ thị LangGraph V1 hoặc V2 có lưu cache JSON từng file."""
    cdir = V2_CACHE_DIR / _slug(cache_tag) / _slug(model)
    cdir.mkdir(parents=True, exist_ok=True)
    cpath = cdir / f"{entry['split']}__{entry['file']}.json"

    if cpath.is_file() and not force:
        cached = json.loads(cpath.read_text(encoding="utf-8"))
        # Chỉ bỏ qua khi đã xong hoặc lỗi tất định (BadRequestError vượt ctx / ValueError PDF scan).
        err = str(cached.get("error") or "")
        if cached.get("status") == "DONE" or "BadRequestError" in err or "ValueError" in err:
            print(f"  [CACHE] {cache_tag} | {model} | {entry['split']}/{entry['file']}", flush=True)
            return cached

    print(f"  [RUN]   {cache_tag} | {model} | {entry['split']}/{entry['file']}...", flush=True)
    client = get_llm_client(timeout=get_llm_timeout_seconds())
    llm_calls = 0

    def _extractor(chunks):
        nonlocal llm_calls
        ext, outs = extract_fields(
            chunks,
            client=client,
            model=model,
            temperature=temperature,
            num_ctx=num_ctx,
            disable_thinking=disable_thinking,
        )
        llm_calls += len(outs)
        return ext

    def _party_extractor(chunks):
        nonlocal llm_calls
        ext, outs = extract_party_fields(
            chunks,
            client=client,
            model=model,
            temperature=temperature,
            num_ctx=num_ctx,
            disable_thinking=disable_thinking,
        )
        llm_calls += len(outs)
        return ext

    def _terms_extractor(chunks):
        nonlocal llm_calls
        ext, outs = extract_terms_fields(
            chunks,
            client=client,
            model=model,
            temperature=temperature,
            num_ctx=num_ctx,
            disable_thinking=disable_thinking,
        )
        llm_calls += len(outs)
        return ext

    def _retry_extractor(chunks, failed_fields):
        nonlocal llm_calls
        res, outs = extract_retry_fields(
            chunks,
            failed_fields,
            client=client,
            model=model,
            temperature=temperature,
            num_ctx=num_ctx,
            disable_thinking=disable_thinking,
        )
        llm_calls += len(outs)
        return res

    def _targeted_retry_extractor(agent_role, chunks, failed_fields):
        nonlocal llm_calls
        res, outs = extract_retry_fields(
            chunks,
            failed_fields,
            client=client,
            model=model,
            temperature=temperature,
            num_ctx=num_ctx,
            disable_thinking=disable_thinking,
            agent_role=agent_role,
        )
        llm_calls += len(outs)
        return res

    t0 = time.perf_counter()
    status = "DONE"
    error_msg: str | None = None
    verified_fields_data: list[dict[str, Any]] = []
    audit_items_data: list[dict[str, Any]] = []
    overall_result: str | None = None
    retry_count = 0
    routing_metrics: dict[str, Any] | None = None
    trace_log: list[dict[str, Any]] = []

    try:
        graph = build_contract_audit_graph(
            extractor=_extractor,
            party_extractor=_party_extractor,
            terms_extractor=_terms_extractor,
            retry_extractor=_retry_extractor,
            targeted_retry_extractor=_targeted_retry_extractor,
            config=config,
        )
        final_state = graph.invoke(make_initial_state(entry["contract_path"], contract_id=0))
        verified_fields_data = [vf.model_dump(mode="json") for vf in final_state.get("verified_fields", [])]
        audit_items_data = [item.model_dump(mode="json") for item in final_state.get("audit_items", [])]
        overall_result = final_state.get("overall_result")
        retry_count = int(final_state.get("retry_count") or 0)
        routing_metrics = final_state.get("routing_metrics")
        trace_log = final_state.get("trace_log", [])
    except ExtractionError as err:
        status = "FAILED"
        error_msg = f"ExtractionError: {err}"
        llm_calls += len(err.raw_outputs)
    except Exception as err:
        status = "FAILED"
        error_msg = f"{type(err).__name__}: {err}"

    elapsed = round(time.perf_counter() - t0, 4)
    record = {
        "cache_tag": cache_tag,
        "model": model,
        "split": entry["split"],
        "file": entry["file"],
        "status": status,
        "error": error_msg,
        "elapsed_seconds": elapsed,
        "llm_calls": llm_calls,
        "retry_count": retry_count,
        "overall_result": overall_result,
        "verified_fields": verified_fields_data,
        "audit_items": audit_items_data,
        "routing_metrics": routing_metrics,
        "trace_log": trace_log,
    }
    cpath.write_text(json.dumps(record, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"     -> {status} | {overall_result or error_msg} | {elapsed:.2f}s | calls={llm_calls}", flush=True)
    return record


def _summarize_doc_records(
    entries: Sequence[dict[str, Any]],
    records_by_file: dict[str, dict[str, Any]],
    *,
    enable_verifier: bool,
    ignore_internal_conflict_for_v1_compat: bool = False,
) -> dict[str, Any]:
    """Tính Precision, Coverage, Overall Match, Audit Exact, False CLEAN và Latency cho tập có ground truth."""
    field_rows: list[dict[str, Any]] = []
    doc_rows: list[dict[str, Any]] = []
    latencies: list[float] = []
    success_count = 0
    total_calls = 0

    for entry in entries:
        fname = entry["file"]
        truth = entry["truth"]
        rec = records_by_file[fname]
        total_calls += int(rec.get("llm_calls") or 0)
        if rec["status"] == "DONE":
            success_count += 1
            latencies.append(float(rec["elapsed_seconds"]))

        vfs = [VerifiedField.model_validate(vf) for vf in rec.get("verified_fields", [])]
        vf_map = {vf.name: vf for vf in vfs}
        for field_name in EXTRACTION_FIELD_NAMES:
            vf = vf_map.get(field_name)
            pred_val = vf.value if vf is not None else None
            status = vf.status if vf is not None else FieldStatus.NOT_PRESENT
            classified = classify_field_result(
                field_name,
                truth["fields"].get(field_name),
                pred_val,
                status,
                enable_verifier=enable_verifier,
            )
            field_rows.append({"file": fname, "field_name": field_name, **classified})

        ais = [AuditItem.model_validate(ai) for ai in rec.get("audit_items", [])]
        strip_conflict = (
            ignore_internal_conflict_for_v1_compat
            and entry.get("split") == "test"
            and "INTERNAL_CONFLICT" not in truth.get("expected_audit_error_types", [])
        )
        if strip_conflict:
            ais = [ai for ai in ais if ai.error_type != "INTERNAL_CONFLICT"]
        overall = rec.get("overall_result")
        if strip_conflict and rec["status"] == "DONE":
            from app.agent.nodes import determine_overall_result

            overall = determine_overall_result(ais)

        doc_rows.append(
            {
                "file": fname,
                "expected_overall_result": truth["expected_overall_result"],
                "actual_overall_result": overall,
                "expected_audit_error_types": truth["expected_audit_error_types"],
                "actual_audit_error_types": [ai.error_type for ai in ais],
                "total_seconds": rec.get("elapsed_seconds"),
                "llm_calls": rec.get("llm_calls", 0),
                "retry_count": rec.get("retry_count", 0),
            }
        )

    fm = compute_field_metrics(field_rows)
    dm = compute_document_metrics(doc_rows)
    med_lat = sorted(latencies)[len(latencies) // 2] if latencies else 0.0
    p90_lat = percentile_nearest_rank(latencies, 90.0) or 0.0

    # Tính False CLEAN rate trên các hồ sơ không phải CLEAN (ground truth != CLEAN).
    non_clean_docs = [d for d in doc_rows if d["expected_overall_result"] != "CLEAN"]
    false_clean_n = sum(1 for d in non_clean_docs if d["actual_overall_result"] == "CLEAN")
    false_clean_rate = (false_clean_n / len(non_clean_docs) * 100.0) if non_clean_docs else 0.0

    return {
        "n_docs": len(entries),
        "success_count": success_count,
        "success_rate_pct": round((success_count / len(entries)) * 100.0, 2) if entries else 0.0,
        "field_precision_pct": round(fm["precision"]["rate"] * 100.0, 2),
        "field_coverage_pct": round(fm["coverage"]["rate"] * 100.0, 2),
        "overall_match_pct": round(dm["overall_accuracy"]["rate"] * 100.0, 2),
        "audit_exact_pct": round(dm["audit_exact_match"]["rate"] * 100.0, 2),
        "false_clean_count": false_clean_n,
        "non_clean_total": len(non_clean_docs),
        "false_clean_rate_pct": round(false_clean_rate, 2),
        "median_latency_s": round(med_lat, 3),
        "p90_latency_s": round(p90_lat, 3),
        "llm_calls": total_calls,
    }


def _evaluate_conflict_detection(
    dev_entries: Sequence[dict[str, Any]],
    test_entries: Sequence[dict[str, Any]],
    long_entries: Sequence[dict[str, Any]],
    real_entries: Sequence[dict[str, Any]],
    out_dir: Path,
) -> list[dict[str, Any]]:
    """Đánh giá độc lập CrossClauseConflictDetector trên toàn bộ 4 tập hợp đồng."""
    detector = CrossClauseConflictDetector()
    # Ground truth mâu thuẫn nội tại thực chất cho các trường (contract_value, party_b_tax_code, effective_date):
    expected_conflicts = {
        "test_006.pdf": {"party_b_tax_code"},
        "test_012.pdf": {"contract_value"},
        "long_007.pdf": {"contract_value"},
        "long_008.pdf": {"party_b_tax_code"},
    }
    rows: list[dict[str, Any]] = []
    for split_name, entries in (
        ("dev", dev_entries),
        ("test", test_entries),
        ("test_long", long_entries),
        ("real", real_entries),
    ):
        tp = fp = fn = tn = 0
        for entry in entries:
            try:
                chunks = parse_document(entry["contract_path"])
            except ValueError:
                continue
            detected = detector.detect(chunks, [])
            det_fields = {item.field_name for item in detected}
            exp_fields = expected_conflicts.get(entry["file"], set())
            if exp_fields:
                if exp_fields.issubset(det_fields):
                    tp += 1
                else:
                    fn += 1
            else:
                if det_fields:
                    fp += 1
                else:
                    tn += 1
        rows.append(
            {
                "split": split_name,
                "tp": tp,
                "fp": fp,
                "fn": fn,
                "tn": tn,
                "recall_pct": round((tp / (tp + fn)) * 100.0, 2) if (tp + fn) > 0 else None,
                "fp_rate_pct": round((fp / (fp + tn)) * 100.0, 2) if (fp + tn) > 0 else 0.0,
            }
        )

    with (out_dir / "conflict_detection_summary.csv").open("w", newline="", encoding="utf-8-sig") as f:
        writer = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
        writer.writeheader()
        writer.writerows(rows)
    return rows


def main() -> None:
    parser = argparse.ArgumentParser(description="Chạy benchmark so sánh V1 vs V2 và Pareto Frontier.")
    parser.add_argument("--skip-llm", action="store_true", help="Chỉ chạy phần không cần LLM (Stress V2 + Retrieval + Conflict).")
    parser.add_argument("--skip-9b", action="store_true", help="Bỏ qua model qwen3.5:9b.")
    parser.add_argument("--force", action="store_true", help="Bỏ qua cache_v2 và chạy lại.")
    args = parser.parse_args()

    V2_OUT_DIR.mkdir(parents=True, exist_ok=True)
    (V2_OUT_DIR / "charts").mkdir(parents=True, exist_ok=True)

    print("=== 1. Stress Test Verifier V1 vs V2 (1.827 ca) ===", flush=True)
    stress_rows, stress_85 = run_stress_comparison(V2_OUT_DIR)
    print(
        f"  At threshold=85 | V1 truncated={stress_85['v1_truncated_quote']*100:.1f}% -> V2={stress_85['v2_truncated_quote']*100:.1f}% | "
        f"V1 1digit={stress_85['v1_wrong_value_1digit']*100:.1f}% -> V2={stress_85['v2_wrong_value_1digit']*100:.1f}% | "
        f"Control FP={stress_85['v2_control_fp']*100:.1f}%",
        flush=True,
    )

    print("=== 2. Retrieval Metrics (Context Reduction & Recall@K) ===", flush=True)
    retrieval_rows = run_retrieval_metrics(V2_OUT_DIR)
    for r in retrieval_rows:
        print(
            f"  {r['split_label']}: orig={r['avg_original_tokens']} -> party={r['avg_party_tokens']} (-{r['party_reduction_pct']}%), "
            f"terms={r['avg_terms_tokens']} (-{r['terms_reduction_pct']}%), recall={r['retrieval_recall_hits']}/{r['retrieval_recall_total']}",
            flush=True,
        )

    dev_entries = load_dataset_entries("dev")
    test_entries = load_dataset_entries("test")
    long_entries = load_long_entries()
    real_entries = load_real_contract_entries()

    print("=== 3. Conflict Detection Evaluation (code thuần) ===", flush=True)
    conflict_rows = _evaluate_conflict_detection(dev_entries, test_entries, long_entries, real_entries, V2_OUT_DIR)
    for cr in conflict_rows:
        print(f"  {cr['split']}: TP={cr['tp']}, FP={cr['fp']}, FN={cr['fn']}, TN={cr['tn']}", flush=True)

    if args.skip_llm:
        print("Đã dừng theo cờ --skip-llm.", flush=True)
        return

    # Cấu hình tiêu chuẩn V2 Full và V1 No Guardrail.
    cfg_v2_full = AgentConfig(
        enable_verifier=True,
        enable_retry=True,
        max_retries=2,
        enable_multi_agent=True,
        enable_context_router=True,
        enable_conflict_detector=True,
    )
    cfg_v1_baseline = AgentConfig(
        enable_verifier=True,
        enable_retry=True,
        max_retries=2,
        enable_multi_agent=False,
        enable_context_router=False,
        enable_conflict_detector=False,
    )
    cfg_v1_no_guardrail = AgentConfig(
        enable_verifier=False,
        enable_retry=False,
        max_retries=0,
        enable_multi_agent=False,
        enable_context_router=False,
        enable_conflict_detector=False,
    )
    cfg_bare_9b = AgentConfig(
        enable_verifier=False,
        enable_retry=False,
        max_retries=0,
        enable_multi_agent=False,
        enable_context_router=True,
        enable_conflict_detector=False,
    )

    model_4b_inst = "frob/qwen3.5-instruct:4b"
    model_4b_base = "qwen3.5:4b"
    model_9b = "qwen3.5:9b"

    print("=== 4. Chạy V1 đối chứng trên test_long + V2 Full trên DEV/TEST/test_long/REAL ===", flush=True)
    v1_long_records = {
        e["file"]: _run_graph_cached(
            cache_tag="v1_baseline",
            entry=e,
            model=model_4b_inst,
            config=cfg_v1_baseline,
            force=args.force,
        )
        for e in long_entries
    }

    v2_dev_records = {
        e["file"]: _run_graph_cached(
            cache_tag="v2_full",
            entry=e,
            model=model_4b_inst,
            config=cfg_v2_full,
            force=args.force,
        )
        for e in dev_entries
    }
    v2_test_records = {
        e["file"]: _run_graph_cached(
            cache_tag="v2_full",
            entry=e,
            model=model_4b_inst,
            config=cfg_v2_full,
            force=args.force,
        )
        for e in test_entries
    }
    v2_long_records = {
        e["file"]: _run_graph_cached(
            cache_tag="v2_full",
            entry=e,
            model=model_4b_inst,
            config=cfg_v2_full,
            force=args.force,
        )
        for e in long_entries
    }
    v2_real_records = {
        e["file"]: _run_graph_cached(
            cache_tag="v2_full",
            entry=e,
            model=model_4b_inst,
            config=cfg_v2_full,
            force=args.force,
        )
        for e in real_entries
    }

    # Đọc số liệu V1 baseline từ eval_v1_baseline/ablation_summary.json và real_contracts_summary.csv
    v1_ablation = json.loads((V1_BASELINE_DIR / "ablation_summary.json").read_text(encoding="utf-8"))
    with (V1_BASELINE_DIR / "real_contracts_summary.csv").open("r", encoding="utf-8-sig") as f:
        v1_real_c = list(csv.DictReader(f))

    v1_long_sum = _summarize_doc_records(long_entries, v1_long_records, enable_verifier=True)
    v2_dev_sum = _summarize_doc_records(dev_entries, v2_dev_records, enable_verifier=True)
    v2_test_sum = _summarize_doc_records(
        test_entries,
        v2_test_records,
        enable_verifier=True,
        ignore_internal_conflict_for_v1_compat=True,
    )
    v2_long_sum = _summarize_doc_records(long_entries, v2_long_records, enable_verifier=True)

    def _extract_v1_split(split_key: str, n_docs: int) -> dict[str, Any]:
        c = v1_ablation["splits"][split_key]["c_verifier_retry"]
        tot_timing = c["doc_metrics"]["timing_seconds"]["total"]
        return {
            "n_docs": n_docs,
            "success_count": n_docs,
            "success_rate_pct": 100.0,
            "field_precision_pct": round(c["field_metrics"]["precision"]["rate"] * 100.0, 2),
            "field_coverage_pct": round(c["field_metrics"]["coverage"]["rate"] * 100.0, 2),
            "overall_match_pct": round(c["doc_metrics"]["overall_accuracy"]["rate"] * 100.0, 2),
            "audit_exact_pct": round(c["doc_metrics"]["audit_exact_match"]["rate"] * 100.0, 2),
            "median_latency_s": round(float(tot_timing["median"] or 0.0), 3),
            "p90_latency_s": round(float(tot_timing["p90"] or 0.0), 3),
            "llm_calls": c["doc_metrics"]["llm_calls"]["total"],
        }

    v1_dev_sum = _extract_v1_split("dev", len(dev_entries))
    v1_test_sum = _extract_v1_split("test", len(test_entries))

    # Real contracts V1 vs V2 comparison
    valid_real_files = [e["file"] for e in real_entries if e["file"] != "contract_001.pdf"]
    v1_real_ok = sum(1 for r in v1_real_c if not (r.get("error") or "").strip())
    v1_real_lats = [float(r["total_seconds"]) for r in v1_real_c if not (r.get("error") or "").strip()]
    v2_real_ok = sum(1 for f in valid_real_files if v2_real_records[f]["status"] == "DONE")
    v2_real_lats = [
        float(v2_real_records[f]["elapsed_seconds"])
        for f in valid_real_files
        if v2_real_records[f]["status"] == "DONE"
    ]

    e2e_rows = [
        {
            "split": "dev",
            "split_label": f"DEV (n={len(dev_entries)})",
            "v1_success_rate_pct": v1_dev_sum["success_rate_pct"],
            "v2_success_rate_pct": v2_dev_sum["success_rate_pct"],
            "v1_precision_pct": v1_dev_sum["field_precision_pct"],
            "v2_precision_pct": v2_dev_sum["field_precision_pct"],
            "v1_overall_pct": v1_dev_sum["overall_match_pct"],
            "v2_overall_pct": v2_dev_sum["overall_match_pct"],
            "v1_median_s": v1_dev_sum["median_latency_s"],
            "v2_median_s": v2_dev_sum["median_latency_s"],
        },
        {
            "split": "test",
            "split_label": f"TEST (n={len(test_entries)})",
            "v1_success_rate_pct": v1_test_sum["success_rate_pct"],
            "v2_success_rate_pct": v2_test_sum["success_rate_pct"],
            "v1_precision_pct": v1_test_sum["field_precision_pct"],
            "v2_precision_pct": v2_test_sum["field_precision_pct"],
            "v1_overall_pct": v1_test_sum["overall_match_pct"],
            "v2_overall_pct": v2_test_sum["overall_match_pct"],
            "v1_median_s": v1_test_sum["median_latency_s"],
            "v2_median_s": v2_test_sum["median_latency_s"],
        },
        {
            "split": "test_long",
            "split_label": f"TEST_LONG (n={len(long_entries)})",
            "v1_success_rate_pct": v1_long_sum["success_rate_pct"],
            "v2_success_rate_pct": v2_long_sum["success_rate_pct"],
            "v1_precision_pct": v1_long_sum["field_precision_pct"],
            "v2_precision_pct": v2_long_sum["field_precision_pct"],
            "v1_overall_pct": v1_long_sum["overall_match_pct"],
            "v2_overall_pct": v2_long_sum["overall_match_pct"],
            "v1_median_s": v1_long_sum["median_latency_s"],
            "v2_median_s": v2_long_sum["median_latency_s"],
        },
        {
            "split": "real",
            "split_label": f"REAL (n={len(valid_real_files)})",
            "v1_success_rate_pct": round((v1_real_ok / len(valid_real_files)) * 100.0, 2),
            "v2_success_rate_pct": round((v2_real_ok / len(valid_real_files)) * 100.0, 2),
            "v1_precision_pct": None,
            "v2_precision_pct": None,
            "v1_overall_pct": None,
            "v2_overall_pct": None,
            "v1_median_s": round(sorted(v1_real_lats)[len(v1_real_lats) // 2], 3) if v1_real_lats else 0.0,
            "v2_median_s": round(sorted(v2_real_lats)[len(v2_real_lats) // 2], 3) if v2_real_lats else 0.0,
        },
    ]
    with (V2_OUT_DIR / "v1_vs_v2_summary.csv").open("w", newline="", encoding="utf-8-sig") as f:
        writer = csv.DictWriter(f, fieldnames=list(e2e_rows[0].keys()))
        writer.writeheader()
        writer.writerows(e2e_rows)
    plot_v1_vs_v2_e2e_comparison(e2e_rows, V2_OUT_DIR / "charts" / "03_v1_vs_v2_e2e_comparison.png")

    # Chi tiết 10 hợp đồng thật V1 vs V2
    v1_real_by_file = {r["file"]: r for r in v1_real_c}
    real_comp_rows: list[dict[str, Any]] = []
    for fname in valid_real_files:
        v1r = v1_real_by_file.get(fname, {})
        v2r = v2_real_records[fname]
        v1_verified = int(v1r.get("verified_count") or 0)
        v2_verified = sum(1 for vf in v2r.get("verified_fields", []) if vf.get("status") == "VERIFIED")
        v1_has_err = bool((v1r.get("error") or "").strip()) or v1r.get("overall_result") == "FAILED"
        real_comp_rows.append(
            {
                "file": fname,
                "v1_status": "FAILED" if v1_has_err else "DONE",
                "v1_overall": v1r.get("overall_result"),
                "v1_verified_count": v1_verified,
                "v1_seconds": round(float(v1r.get("total_seconds") or 0.0), 3),
                "v2_status": v2r.get("status"),
                "v2_overall": v2r.get("overall_result"),
                "v2_verified_count": v2_verified,
                "v2_seconds": v2r.get("elapsed_seconds"),
                "v2_conflicts": sum(1 for ai in v2r.get("audit_items", []) if ai.get("error_type") == "INTERNAL_CONFLICT"),
            }
        )
    with (V2_OUT_DIR / "real_contracts_v1_vs_v2.csv").open("w", newline="", encoding="utf-8-sig") as f:
        writer = csv.DictWriter(f, fieldnames=list(real_comp_rows[0].keys()))
        writer.writeheader()
        writer.writerows(real_comp_rows)
    plot_real_contracts_v1_vs_v2(
        real_comp_rows,
        V2_OUT_DIR / "charts" / "05_real_contracts_v1_vs_v2.png",
    )

    print("=== 5. Pareto Frontier (4B Instruct vs 4B Base vs 9B trần) ===", flush=True)
    pareto_entries_26 = [*test_entries, *long_entries]
    pareto_entries_9b = [e for e in pareto_entries_26 if e["file"] in PARETO_9B_FILES]

    # 1) frob/qwen3.5-instruct:4b — V1 No Guardrail (n=26)
    inst_v1_ng = {
        e["file"]: _run_graph_cached(
            cache_tag="v1_no_guardrail",
            entry=e,
            model=model_4b_inst,
            config=cfg_v1_no_guardrail,
            force=args.force,
        )
        for e in pareto_entries_26
    }
    # 2) frob/qwen3.5-instruct:4b — V2 Full đã có từ bước 4
    inst_v2_full = {**v2_test_records, **v2_long_records}

    # 3) qwen3.5:4b — V1 No Guardrail (n=26) & V2 Full (n=26) với disable_thinking=True
    base4b_v1_ng = {
        e["file"]: _run_graph_cached(
            cache_tag="v1_no_guardrail",
            entry=e,
            model=model_4b_base,
            config=cfg_v1_no_guardrail,
            disable_thinking=True,
            force=args.force,
        )
        for e in pareto_entries_26
    }
    base4b_v2_full = {
        e["file"]: _run_graph_cached(
            cache_tag="v2_full",
            entry=e,
            model=model_4b_base,
            config=cfg_v2_full,
            disable_thinking=True,
            force=args.force,
        )
        for e in pareto_entries_26
    }

    pareto_specs: list[tuple[str, str, str, Sequence[dict[str, Any]], dict[str, dict[str, Any]], bool, bool]] = [
        ("Instruct-4B (V1 trần)", model_4b_inst, "v1_no_guardrail", pareto_entries_26, inst_v1_ng, False, True),
        ("Instruct-4B (V2 Full)", model_4b_inst, "v2_full", pareto_entries_26, inst_v2_full, True, True),
        ("Qwen3.5-4B (V1 trần)", model_4b_base, "v1_no_guardrail", pareto_entries_26, base4b_v1_ng, False, True),
        ("Qwen3.5-4B (V2 Full)", model_4b_base, "v2_full", pareto_entries_26, base4b_v2_full, True, True),
    ]

    if not args.skip_9b:
        bare9b_records = {
            e["file"]: _run_graph_cached(
                cache_tag="bare_9b_router",
                entry=e,
                model=model_9b,
                config=cfg_bare_9b,
                disable_thinking=True,
                force=args.force,
            )
            for e in pareto_entries_9b
        }
        pareto_specs.append(
            ("Qwen3.5-9B (Chạy trần)", model_9b, "bare_9b", pareto_entries_9b, bare9b_records, False, True)
        )

    pareto_rows: list[dict[str, Any]] = []
    for label, model_name, cfg_kind, ents, recs, use_verifier, compat_v1 in pareto_specs:
        summary = _summarize_doc_records(
            ents,
            recs,
            enable_verifier=use_verifier,
            ignore_internal_conflict_for_v1_compat=compat_v1,
        )
        pareto_rows.append(
            {
                "label": label,
                "model": model_name,
                "config_kind": cfg_kind,
                **summary,
            }
        )

    with (V2_OUT_DIR / "pareto_frontier.csv").open("w", newline="", encoding="utf-8-sig") as f:
        writer = csv.DictWriter(f, fieldnames=list(pareto_rows[0].keys()))
        writer.writeheader()
        writer.writerows(pareto_rows)
    plot_pareto_frontier(pareto_rows, V2_OUT_DIR / "charts" / "04_pareto_frontier_models.png")

    meta = collect_metadata(
        run_id="eval_v2_comparison",
        model=model_4b_inst,
        temperature=0.0,
        num_ctx=4096,
        citation_threshold=85.0,
        name_match_threshold=90.0,
        name_score_margin=5.0,
        max_retries=2,
        dataset_entries=[*dev_entries, *test_entries, *long_entries],
    )
    (V2_OUT_DIR / "metadata.json").write_text(json.dumps(meta, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    # Sinh báo cáo markdown tổng hợp kết quả thực nghiệm V2
    report_lines = [
        "# Báo cáo So sánh Hệ thống V1 vs V2 (`eval_v2_comparison`)",
        "",
        f"- **Thời điểm:** `{meta['timestamp']}`",
        f"- **Git commit:** `{meta['git_commit']}`",
        f"- **Model chính:** `{model_4b_inst}` | **Pareto:** `{model_4b_inst}`, `{model_4b_base}`, `{model_9b}` | `num_ctx=4096`",
        "",
        "## 1. Stress Test Verifier V1 vs V2 (n=1.827 ca, CITATION_THRESHOLD=85)",
        "",
        "| Chỉ số | V1 Baseline | V2 Upgraded |",
        "|---|---:|---:|",
        f"| `truncated_quote` Recall | {stress_85['v1_truncated_quote']*100:.1f}% | {stress_85['v2_truncated_quote']*100:.1f}% |",
        f"| `wrong_value_1digit` Recall | {stress_85['v1_wrong_value_1digit']*100:.1f}% | {stress_85['v2_wrong_value_1digit']*100:.1f}% |",
        f"| `Semantic/Structural` Recall | {stress_85['v1_semantic_recall']*100:.1f}% | {stress_85['v2_semantic_recall']*100:.1f}% |",
        f"| `Control FP` (Bắt oan) | {stress_85['v1_control_fp']*100:.1f}% | {stress_85['v2_control_fp']*100:.1f}% |",
        "",
        "## 2. Retrieval Metrics (Hybrid BM25 Context Router)",
        "",
        "| Tập | Số file | Token gốc TB | Party TB (Giảm %) | Terms TB (Giảm %) | Retrieval Recall@K |",
        "|---|---:|---:|---|---|---|",
    ]
    for r in retrieval_rows:
        rec_txt = f"{r['retrieval_recall_hits']}/{r['retrieval_recall_total']} ({r['retrieval_recall_pct']}%)" if r["retrieval_recall_pct"] is not None else "N/A"
        report_lines.append(
            f"| `{r['split_label']}` | {r['n_docs']} | {r['avg_original_tokens']} | "
            f"{r['avg_party_tokens']} (-{r['party_reduction_pct']}%) | "
            f"{r['avg_terms_tokens']} (-{r['terms_reduction_pct']}%) | {rec_txt} |"
        )
    report_lines.extend(
        [
            "",
            "## 3. End-to-End Before (V1) vs After (V2) — `frob/qwen3.5-instruct:4b`",
            "",
            "| Tập | V1 Success % | V2 Success % | V1 Overall % | V2 Overall % | V1 Median (s) | V2 Median (s) |",
            "|---|---:|---:|---:|---:|---:|---:|",
        ]
    )
    for r in e2e_rows:
        v1_ov = f"{r['v1_overall_pct']}%" if r["v1_overall_pct"] is not None else "-"
        v2_ov = f"{r['v2_overall_pct']}%" if r["v2_overall_pct"] is not None else "-"
        report_lines.append(
            f"| `{r['split_label']}` | {r['v1_success_rate_pct']}% | {r['v2_success_rate_pct']}% | "
            f"{v1_ov} | {v2_ov} | {r['v1_median_s']}s | {r['v2_median_s']}s |"
        )

    report_lines.extend(
        [
            "",
            "## 4. Hợp đồng thật `contract_009.docx` & `contract_010.docx` (num_ctx=4096)",
            "",
            "| File | V1 Status | V1 Verified | V2 Status | V2 Overall | V2 Verified | V2 Latency |",
            "|---|---|---:|---|---|---:|---:|",
        ]
    )
    for rc in real_comp_rows:
        report_lines.append(
            f"| `{rc['file']}` | {rc['v1_status']} | {rc['v1_verified_count']}/7 | "
            f"{rc['v2_status']} | {rc['v2_overall']} | {rc['v2_verified_count']}/7 | {rc['v2_seconds']}s |"
        )

    report_lines.extend(
        [
            "",
            "## 5. Pareto Frontier (Model & Kiến trúc trên GPU 4 GB)",
            "",
            "| Cấu hình | n | Success % | Precision % | Overall % | False CLEAN % | Median (s) | P90 (s) |",
            "|---|---:|---:|---:|---:|---:|---:|---:|",
        ]
    )
    for pr in pareto_rows:
        report_lines.append(
            f"| {pr['label']} | {pr['n_docs']} | {pr['success_rate_pct']}% | {pr['field_precision_pct']}% | "
            f"{pr['overall_match_pct']}% | {pr['false_clean_rate_pct']}% | {pr['median_latency_s']}s | {pr['p90_latency_s']}s |"
        )

    (V2_OUT_DIR / "report.md").write_text("\n".join(report_lines) + "\n", encoding="utf-8")
    print(f"\nHoàn tất benchmark V2! Kết quả lưu tại: {V2_OUT_DIR}", flush=True)


if __name__ == "__main__":
    main()
