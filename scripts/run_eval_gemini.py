"""Chạy thử nghiệm đối chứng với API Gemini (gemini-3.5-flash-lite) dùng chung hạ tầng V2."""

from __future__ import annotations

import argparse
import csv
import json
import sys
import time
from pathlib import Path
from typing import Any

from openai import OpenAI, RateLimitError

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
from scripts.eval_runner import _slug, load_dataset_entries, load_real_contract_entries
from scripts.plot_v2_comparison import plot_pareto_frontier
from scripts.run_eval_v2 import (
    V2_CACHE_DIR,
    V2_OUT_DIR,
    _summarize_doc_records,
    load_long_entries,
)

GEMINI_BASE_URL = "https://generativelanguage.googleapis.com/v1beta/openai/"
GEMINI_MODEL = "gemini-3.5-flash-lite"


def _call_with_backoff(fn, *, pace_seconds: float = 0.6, max_attempts: int = 5):
    """Gọi hàm LLM kèm nghỉ nhịp và exponential backoff khi gặp HTTP 429 trên free tier."""
    delay = 3.0
    for attempt in range(max_attempts):
        if pace_seconds > 0:
            time.sleep(pace_seconds)
        try:
            return fn()
        except RateLimitError:
            if attempt == max_attempts - 1:
                raise
            print(f"    [429 RateLimit] Chờ {delay:.1f}s rồi thử lại...", flush=True)
            time.sleep(delay)
            delay = min(delay * 2.0, 30.0)


def _run_gemini_cached(
    *,
    client: OpenAI,
    cache_tag: str,
    entry: dict[str, Any],
    model: str,
    config: AgentConfig,
    force: bool = False,
) -> dict[str, Any]:
    """Chạy đồ thị với Gemini API (num_ctx=None để không gửi extra_body của Ollama), lưu cache an toàn."""
    cdir = V2_CACHE_DIR / _slug(cache_tag) / _slug(model)
    cdir.mkdir(parents=True, exist_ok=True)
    cpath = cdir / f"{entry['split']}__{entry['file']}.json"

    if cpath.is_file() and not force:
        cached = json.loads(cpath.read_text(encoding="utf-8"))
        err = str(cached.get("error") or "")
        if cached.get("status") == "DONE" or "ValueError" in err:
            print(f"  [CACHE] {cache_tag} | {model} | {entry['split']}/{entry['file']}", flush=True)
            return cached

    print(f"  [RUN]   {cache_tag} | {model} | {entry['split']}/{entry['file']}...", flush=True)
    llm_calls = 0

    def _extractor(chunks):
        nonlocal llm_calls
        ext, outs = _call_with_backoff(
            lambda: extract_fields(
                chunks,
                client=client,
                model=model,
                temperature=0.0,
                num_ctx=0,
                disable_thinking=False,
            )
        )
        llm_calls += len(outs)
        return ext

    def _party_extractor(chunks):
        nonlocal llm_calls
        ext, outs = _call_with_backoff(
            lambda: extract_party_fields(
                chunks,
                client=client,
                model=model,
                temperature=0.0,
                num_ctx=0,
                disable_thinking=False,
            )
        )
        llm_calls += len(outs)
        return ext

    def _terms_extractor(chunks):
        nonlocal llm_calls
        ext, outs = _call_with_backoff(
            lambda: extract_terms_fields(
                chunks,
                client=client,
                model=model,
                temperature=0.0,
                num_ctx=0,
                disable_thinking=False,
            )
        )
        llm_calls += len(outs)
        return ext

    def _retry_extractor(chunks, failed_fields):
        nonlocal llm_calls
        res, outs = _call_with_backoff(
            lambda: extract_retry_fields(
                chunks,
                failed_fields,
                client=client,
                model=model,
                temperature=0.0,
                num_ctx=0,
                disable_thinking=False,
            )
        )
        llm_calls += len(outs)
        return res

    def _targeted_retry_extractor(agent_role, chunks, failed_fields):
        nonlocal llm_calls
        res, outs = _call_with_backoff(
            lambda: extract_retry_fields(
                chunks,
                failed_fields,
                client=client,
                model=model,
                temperature=0.0,
                num_ctx=0,
                disable_thinking=False,
                agent_role=agent_role,
            )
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


def main() -> None:
    parser = argparse.ArgumentParser(description="Chạy benchmark đối chứng trên Gemini 3.5 Flash Lite.")
    parser.add_argument("--force", action="store_true", help="Bỏ qua cache_v2 và gọi lại API.")
    args = parser.parse_args()

    api_key = get_setting("GEMINI_API_KEY")
    if not api_key or not api_key.strip():
        raise RuntimeError("Thiếu GEMINI_API_KEY trong file .env")

    client = OpenAI(base_url=GEMINI_BASE_URL, api_key=api_key.strip(), timeout=120.0)

    cfg_full = AgentConfig(
        enable_verifier=True,
        enable_retry=True,
        max_retries=2,
        enable_multi_agent=True,
        enable_context_router=True,
        enable_conflict_detector=True,
    )
    cfg_bare = AgentConfig(
        enable_verifier=False,
        enable_retry=False,
        max_retries=0,
        enable_multi_agent=False,
        enable_context_router=False,
        enable_conflict_detector=False,
    )

    dev_entries = load_dataset_entries("dev")
    test_entries = load_dataset_entries("test")
    long_entries = load_long_entries()
    real_entries = load_real_contract_entries()

    print(f"=== 1. Chạy Full Pipeline trên {GEMINI_MODEL} (DEV/TEST/TEST_LONG/REAL) ===", flush=True)
    full_dev = {e["file"]: _run_gemini_cached(client=client, cache_tag="gemini_full", entry=e, model=GEMINI_MODEL, config=cfg_full, force=args.force) for e in dev_entries}
    full_test = {e["file"]: _run_gemini_cached(client=client, cache_tag="gemini_full", entry=e, model=GEMINI_MODEL, config=cfg_full, force=args.force) for e in test_entries}
    full_long = {e["file"]: _run_gemini_cached(client=client, cache_tag="gemini_full", entry=e, model=GEMINI_MODEL, config=cfg_full, force=args.force) for e in long_entries}
    full_real = {e["file"]: _run_gemini_cached(client=client, cache_tag="gemini_full", entry=e, model=GEMINI_MODEL, config=cfg_full, force=args.force) for e in real_entries}

    print(f"=== 2. Chạy trần (Không Guardrail/Router) trên {GEMINI_MODEL} (TEST + TEST_LONG, n=26) ===", flush=True)
    bare_entries = [*test_entries, *long_entries]
    bare_recs = {e["file"]: _run_gemini_cached(client=client, cache_tag="gemini_bare", entry=e, model=GEMINI_MODEL, config=cfg_bare, force=args.force) for e in bare_entries}

    # Tổng hợp kết quả theo từng tập cho Gemini
    summary_rows = [
        {"split": "dev", "mode": "full_pipeline", **_summarize_doc_records(dev_entries, full_dev, enable_verifier=True)},
        {"split": "test", "mode": "full_pipeline", **_summarize_doc_records(test_entries, full_test, enable_verifier=True, ignore_internal_conflict_for_v1_compat=True)},
        {"split": "test_long", "mode": "full_pipeline", **_summarize_doc_records(long_entries, full_long, enable_verifier=True)},
        {"split": "test+test_long", "mode": "bare_no_guardrail", **_summarize_doc_records(bare_entries, bare_recs, enable_verifier=False, ignore_internal_conflict_for_v1_compat=True)},
        {"split": "test+test_long", "mode": "full_pipeline", **_summarize_doc_records(bare_entries, {**full_test, **full_long}, enable_verifier=True, ignore_internal_conflict_for_v1_compat=True)},
    ]

    V2_OUT_DIR.mkdir(parents=True, exist_ok=True)
    with (V2_OUT_DIR / "gemini_summary.csv").open("w", newline="", encoding="utf-8-sig") as f:
        writer = csv.DictWriter(f, fieldnames=list(summary_rows[0].keys()))
        writer.writeheader()
        writer.writerows(summary_rows)

    real_rows = []
    for e in real_entries:
        if e["file"] == "contract_001.pdf":
            continue
        r = full_real[e["file"]]
        real_rows.append(
            {
                "file": e["file"],
                "status": r["status"],
                "overall_result": r["overall_result"],
                "verified_count": sum(1 for vf in r.get("verified_fields", []) if vf.get("status") == "VERIFIED"),
                "seconds": r["elapsed_seconds"],
                "llm_calls": r["llm_calls"],
                "conflicts": sum(1 for ai in r.get("audit_items", []) if ai.get("error_type") == "INTERNAL_CONFLICT"),
            }
        )
    with (V2_OUT_DIR / "gemini_real_contracts.csv").open("w", newline="", encoding="utf-8-sig") as f:
        writer = csv.DictWriter(f, fieldnames=list(real_rows[0].keys()))
        writer.writeheader()
        writer.writerows(real_rows)

    # Cập nhật pareto_frontier.csv: giữ các dòng Ollama cũ và thêm/cập nhật 2 dòng Gemini.
    pareto_csv = V2_OUT_DIR / "pareto_frontier.csv"
    existing_pareto: list[dict[str, Any]] = []
    if pareto_csv.is_file():
        with pareto_csv.open("r", encoding="utf-8-sig") as f:
            existing_pareto = [row for row in csv.DictReader(f) if row.get("model") != GEMINI_MODEL]

    gem_bare_sum = _summarize_doc_records(bare_entries, bare_recs, enable_verifier=False, ignore_internal_conflict_for_v1_compat=True)
    gem_full_sum = _summarize_doc_records(bare_entries, {**full_test, **full_long}, enable_verifier=True, ignore_internal_conflict_for_v1_compat=True)
    existing_pareto.extend(
        [
            {"label": "Gemini-3.5-Flash-Lite (Chạy trần)", "model": GEMINI_MODEL, "config_kind": "gemini_bare", **gem_bare_sum},
            {"label": "Gemini-3.5-Flash-Lite (Full Pipeline)", "model": GEMINI_MODEL, "config_kind": "gemini_full", **gem_full_sum},
        ]
    )
    with pareto_csv.open("w", newline="", encoding="utf-8-sig") as f:
        writer = csv.DictWriter(f, fieldnames=list(existing_pareto[0].keys()))
        writer.writeheader()
        writer.writerows(existing_pareto)

    plot_pareto_frontier(existing_pareto, V2_OUT_DIR / "charts" / "04_pareto_frontier_models.png")
    print("\nHoàn tất benchmark Gemini 3.5 Flash Lite!", flush=True)
    for row in summary_rows:
        print(
            f"  {row['split']} | {row['mode']} -> Success={row['success_rate_pct']}%, "
            f"Prec={row['field_precision_pct']}%, Overall={row['overall_match_pct']}%, "
            f"FalseCLEAN={row['false_clean_rate_pct']}%, Median={row['median_latency_s']}s",
            flush=True,
        )


if __name__ == "__main__":
    main()
