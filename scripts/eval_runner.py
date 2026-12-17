"""Bộ điều phối đánh giá Tuần 7: cache first-pass, grid-search vét cạn, ablation 3 cấu hình, stress test, file thật và xuất báo cáo/biểu đồ."""

from __future__ import annotations

import csv
import hashlib
import importlib.metadata
import json
import os
import platform
import subprocess
import sys
import time
from collections.abc import Sequence
from pathlib import Path
from typing import Any

import httpx

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.agent.graph import build_contract_audit_graph, make_initial_state
from app.agent.nodes import AgentConfig
from app.core.config import get_setting
from app.extraction.extractor import ExtractionError, extract_fields, extract_retry_fields
from app.extraction.schema import ExtractedField, FieldStatus, RawExtraction, VerifiedField
from app.guardrails.citation_verifier import EXTRACTION_FIELD_NAMES, CitationVerifier
from app.llm.client import (
    get_llm_client,
    get_llm_model,
    get_llm_num_ctx,
    get_llm_temperature,
    get_llm_timeout_seconds,
)
from app.parsing.document_parser import parse_document
from app.reconciliation.engine import ReconciliationEngine
from scripts.eval_metrics import (
    STRESS_THRESHOLDS,
    build_stress_dataset,
    classify_field_result,
    compute_document_metrics,
    compute_field_metrics,
    evaluate_stress_cases,
    percentile_nearest_rank,
)
from scripts.plot_benchmark import generate_all_charts

DEV_CONTRACTS_DIR = ROOT / "data" / "contracts"
DEV_GT_DIR = ROOT / "data" / "ground_truth"
TEST_CONTRACTS_DIR = ROOT / "data" / "test" / "contracts"
TEST_GT_DIR = ROOT / "data" / "test" / "ground_truth"
EVAL_ROOT_DIR = ROOT / "data" / "eval"
EVAL_CACHE_DIR = EVAL_ROOT_DIR / "cache"

HARDWARE_DESCRIPTION = "laptop Acer Nitro 5 AN515-54, GPU 4 GB, RAM khoảng 23 GB"


def _slug(text: str) -> str:
    return "".join(ch if ch.isalnum() or ch in {"-", "_", "."} else "_" for ch in text)


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _run_cmd_capture(args: list[str]) -> str | None:
    try:
        proc = subprocess.run(args, cwd=ROOT, capture_output=True, text=True, check=False)
        if proc.returncode == 0:
            return proc.stdout.strip()
    except OSError:
        return None
    return None


def _get_ollama_version() -> str:
    base_url = get_setting("LLM_BASE_URL", "http://localhost:11434/v1") or "http://localhost:11434/v1"
    root_url = base_url.rstrip("/")
    if root_url.endswith("/v1"):
        root_url = root_url[:-3]
    try:
        resp = httpx.get(f"{root_url}/api/version", timeout=2.0)
        if resp.status_code == 200:
            return str(resp.json().get("version", "unknown"))
    except httpx.HTTPError:
        pass
    return "unreachable"


def collect_metadata(
    *,
    run_id: str,
    model: str,
    temperature: float,
    num_ctx: int | None,
    citation_threshold: float,
    name_match_threshold: float,
    name_score_margin: float,
    max_retries: int,
    dataset_entries: Sequence[dict[str, Any]],
) -> dict[str, Any]:
    """Thu thập đầy đủ metadata thực tế cho mỗi lần đánh giá."""
    git_commit = _run_cmd_capture(["git", "rev-parse", "HEAD"]) or "unknown"
    tag_exists = _run_cmd_capture(["git", "rev-parse", "--verify", "eval-freeze"])
    if tag_exists:
        diff_stat = _run_cmd_capture(["git", "diff", "--stat", "eval-freeze", "--", "app/"]) or "không có thay đổi"
    else:
        diff_stat = "chưa đóng băng"

    packages = {}
    for pkg in ("langgraph", "pydantic", "rapidfuzz", "pdfplumber", "python-docx", "openai", "matplotlib"):
        try:
            packages[pkg] = importlib.metadata.version(pkg)
        except importlib.metadata.PackageNotFoundError:
            packages[pkg] = "not-installed"

    return {
        "run_id": run_id,
        "timestamp": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
        "git_commit": git_commit,
        "eval_freeze_diff_app": diff_stat,
        "model": model,
        "temperature": temperature,
        "num_ctx": num_ctx,
        "citation_threshold": citation_threshold,
        "name_match_threshold": name_match_threshold,
        "name_score_margin": name_score_margin,
        "max_retries": max_retries,
        "python_version": platform.python_version(),
        "ollama_version": _get_ollama_version(),
        "packages": packages,
        "hardware": HARDWARE_DESCRIPTION,
        "files": [
            {
                "split": entry["split"],
                "file": entry["file"],
                "sha256": _sha256(entry["contract_path"]),
            }
            for entry in dataset_entries
        ],
    }


def load_dataset_entries(
    dataset: str,
    *,
    only: Sequence[str] | None = None,
    limit: int | None = None,
) -> list[dict[str, Any]]:
    """Nạp danh sách hợp đồng có ground truth theo split dev | test | all."""
    entries: list[dict[str, Any]] = []
    targets: list[tuple[str, Path, Path]] = []
    if dataset in {"dev", "all"}:
        targets.append(("dev", DEV_CONTRACTS_DIR, DEV_GT_DIR))
    if dataset in {"test", "all"}:
        targets.append(("test", TEST_CONTRACTS_DIR, TEST_GT_DIR))

    only_set = set(only) if only else None
    for split, contracts_dir, gt_dir in targets:
        if not contracts_dir.is_dir() or not gt_dir.is_dir():
            continue
        for path in sorted(contracts_dir.iterdir()):
            if path.suffix.lower() not in {".pdf", ".docx"}:
                continue
            gt_path = gt_dir / f"{path.name}.json"
            if not gt_path.is_file():
                continue
            if only_set and path.name not in only_set:
                continue
            truth = json.loads(gt_path.read_text(encoding="utf-8"))
            entries.append(
                {
                    "split": split,
                    "file": path.name,
                    "contract_path": path,
                    "gt_path": gt_path,
                    "truth": truth,
                }
            )

    if limit is not None and limit > 0:
        entries = entries[:limit]
    return entries


def load_real_contract_entries(
    *,
    only: Sequence[str] | None = None,
    limit: int | None = None,
) -> list[dict[str, Any]]:
    """Nạp 5 hợp đồng thật trên mạng (không có ground truth) nằm trong data/contracts/."""
    only_set = set(only) if only else None
    entries: list[dict[str, Any]] = []
    if not DEV_CONTRACTS_DIR.is_dir():
        return entries
    for path in sorted(DEV_CONTRACTS_DIR.iterdir()):
        if path.suffix.lower() not in {".pdf", ".docx"}:
            continue
        if (DEV_GT_DIR / f"{path.name}.json").is_file():
            continue
        if only_set and path.name not in only_set:
            continue
        entries.append(
            {
                "split": "real",
                "file": path.name,
                "contract_path": path,
                "truth": None,
            }
        )
    if limit is not None and limit > 0:
        entries = entries[:limit]
    return entries


def _cache_dir_for_llm(model: str, temperature: float, num_ctx: int | None) -> Path:
    ctx_tag = str(num_ctx) if num_ctx is not None else "default"
    return EVAL_CACHE_DIR / f"{_slug(model)}__t{temperature}__ctx{ctx_tag}"


def _first_pass_cache_path(
    *,
    model: str,
    temperature: float,
    num_ctx: int | None,
    split: str,
    file_name: str,
) -> Path:
    return _cache_dir_for_llm(model, temperature, num_ctx) / f"{split}__{file_name}.json"


def _retry_cache_path(
    *,
    model: str,
    temperature: float,
    num_ctx: int | None,
    citation_threshold: float,
    max_retries: int,
    split: str,
    file_name: str,
) -> Path:
    base = _cache_dir_for_llm(model, temperature, num_ctx)
    return base / "retries" / f"ct{int(citation_threshold)}__mr{max_retries}" / f"{split}__{file_name}.json"


def run_extract_cache(
    *,
    entries: Sequence[dict[str, Any]],
    model: str,
    temperature: float,
    num_ctx: int | None,
    timeout_seconds: float,
    force: bool = False,
) -> dict[str, Any]:
    """Trích xuất first-pass và lưu cache theo từng file để có thể chạy tiếp nếu bị ngắt."""
    client = get_llm_client(timeout=timeout_seconds)
    cached_count = 0
    executed_count = 0
    error_count = 0

    for idx, entry in enumerate(entries, start=1):
        split = entry["split"]
        fname = entry["file"]
        cpath = _first_pass_cache_path(
            model=model,
            temperature=temperature,
            num_ctx=num_ctx,
            split=split,
            file_name=fname,
        )
        cpath.parent.mkdir(parents=True, exist_ok=True)
        if cpath.is_file() and not force:
            existing_cache = json.loads(cpath.read_text(encoding="utf-8"))
            err_text = str(existing_cache.get("error") or "")
            # Chỉ bỏ qua khi đã trích xuất thành công hoặc lỗi tất định (schema / PDF scan không đọc được);
            # các lỗi kết nối / 404 / timeout của Ollama sẽ tự động chạy lại khi resume.
            if (
                existing_cache.get("raw_extraction") is not None
                or err_text.startswith("ExtractionError:")
                or err_text.startswith("ValueError:")
            ):
                cached_count += 1
                print(f"[extract {idx}/{len(entries)}] [CACHE] {split}/{fname}", flush=True)
                continue

        print(f"[extract {idx}/{len(entries)}] [LLM]   {split}/{fname} (t={temperature}, ctx={num_ctx})...", flush=True)
        t0 = time.perf_counter()
        chunks: list[dict] = []
        parse_seconds = 0.0

        t1 = time.perf_counter()
        raw_outputs: list[str] = []
        raw_extraction_dict: dict | None = None
        err_msg: str | None = None
        try:
            chunks = parse_document(entry["contract_path"])
            parse_seconds = time.perf_counter() - t0
            t1 = time.perf_counter()
            extraction, raw_outputs = extract_fields(
                chunks,
                client=client,
                model=model,
                temperature=temperature,
                num_ctx=num_ctx,
            )
            raw_extraction_dict = extraction.model_dump(mode="json")
        except ExtractionError as error:
            raw_outputs = error.raw_outputs
            err_msg = f"{type(error).__name__}: {error}"
            error_count += 1
        except Exception as error:
            if parse_seconds == 0.0:
                parse_seconds = time.perf_counter() - t0
            err_msg = f"{type(error).__name__}: {error}"
            error_count += 1
        extract_seconds = time.perf_counter() - t1

        payload = {
            "split": split,
            "file": fname,
            "file_sha256": _sha256(entry["contract_path"]),
            "model": model,
            "temperature": temperature,
            "num_ctx": num_ctx,
            "parse_seconds": round(parse_seconds, 4),
            "extract_seconds": round(extract_seconds, 4),
            "raw_outputs": raw_outputs,
            "raw_extraction": raw_extraction_dict,
            "error": err_msg,
        }
        cpath.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        executed_count += 1
        status_note = f"LỖI: {err_msg}" if err_msg else f"OK ({extract_seconds:.1f}s)"
        print(f"    -> {status_note}", flush=True)

    return {
        "total": len(entries),
        "from_cache": cached_count,
        "executed_llm": executed_count,
        "errors": error_count,
    }


def _load_cached_first_pass(
    *,
    entry: dict[str, Any],
    model: str,
    temperature: float,
    num_ctx: int | None,
) -> dict[str, Any] | None:
    cpath = _first_pass_cache_path(
        model=model,
        temperature=temperature,
        num_ctx=num_ctx,
        split=entry["split"],
        file_name=entry["file"],
    )
    if not cpath.is_file():
        return None
    return json.loads(cpath.read_text(encoding="utf-8"))


def evaluate_single_configuration(
    *,
    entries: Sequence[dict[str, Any]],
    model: str,
    temperature: float,
    num_ctx: int | None,
    enable_verifier: bool,
    enable_retry: bool,
    max_retries: int,
    citation_threshold: float,
    name_match_threshold: float,
    name_score_margin: float,
    live_retry: bool = False,
    timeout_seconds: float = 300.0,
) -> dict[str, Any]:
    """Chạy đồ thị LangGraph cho 1 cấu hình dựa trên first-pass cache (gọi retry LLM nếu bật & được phép)."""
    llm_client = get_llm_client(timeout=timeout_seconds) if live_retry else None
    per_file_results: list[dict[str, Any]] = []
    missing_cache_files: list[str] = []

    for entry in entries:
        split = entry["split"]
        fname = entry["file"]
        cached = _load_cached_first_pass(
            entry=entry,
            model=model,
            temperature=temperature,
            num_ctx=num_ctx,
        )
        if cached is None:
            missing_cache_files.append(f"{split}/{fname}")
            continue

        parse_sec = float(cached.get("parse_seconds") or 0.0)
        extract_sec = float(cached.get("extract_seconds") or 0.0)

        if cached.get("raw_extraction") is None:
            # First-pass lỗi JSON -> không có kết quả
            truth = entry["truth"]
            field_rows = []
            if truth is not None:
                for field_name in EXTRACTION_FIELD_NAMES:
                    cls = classify_field_result(
                        field_name,
                        truth["fields"].get(field_name),
                        None,
                        FieldStatus.NOT_PRESENT,
                        enable_verifier,
                    )
                    field_rows.append({"file": fname, "field_name": field_name, **cls})
            per_file_results.append(
                {
                    "split": split,
                    "file": fname,
                    "template": truth.get("template") if truth else None,
                    "template_seen_in_dev": truth.get("template_seen_in_dev", True) if truth else True,
                    "conflicting_info": truth.get("conflicting_info", False) if truth else False,
                    "expected_overall_result": truth["expected_overall_result"] if truth else None,
                    "actual_overall_result": "FAILED",
                    "expected_audit_error_types": truth["expected_audit_error_types"] if truth else [],
                    "actual_audit_error_types": [],
                    "parse_seconds": parse_sec,
                    "extract_seconds": extract_sec,
                    "verify_seconds": 0.0,
                    "retry_seconds": 0.0,
                    "total_seconds": parse_sec + extract_sec,
                    "llm_calls": max(1, len(cached.get("raw_outputs") or [])),
                    "retry_count": 0,
                    "fields": [],
                    "audit_items": [],
                    "field_eval_rows": field_rows,
                    "error": cached.get("error"),
                }
            )
            continue

        raw_extraction = RawExtraction.model_validate(cached["raw_extraction"])
        chunks = parse_document(entry["contract_path"])

        verify_sec = 0.0
        retry_sec = 0.0
        retry_llm_calls = 0

        # Kiểm tra cache retry riêng cho cấu hình (enable_retry=True)
        retry_cache_file = _retry_cache_path(
            model=model,
            temperature=temperature,
            num_ctx=num_ctx,
            citation_threshold=citation_threshold,
            max_retries=max_retries,
            split=split,
            file_name=fname,
        )
        cached_retry_rounds: list[dict[str, Any]] | None = None
        if enable_verifier and enable_retry and max_retries > 0 and retry_cache_file.is_file():
            retry_payload = json.loads(retry_cache_file.read_text(encoding="utf-8"))
            cached_retry_rounds = retry_payload.get("rounds", [])

        recorded_rounds: list[dict[str, Any]] = []
        round_idx = 0

        def cached_parser(_path: object) -> list[dict]:
            return chunks

        def cached_extractor(_chunks: Sequence[dict]) -> RawExtraction:
            return raw_extraction

        def timed_verifier(raw: RawExtraction, doc_chunks: Sequence[dict]) -> list[VerifiedField]:
            nonlocal verify_sec
            t_start = time.perf_counter()
            res = CitationVerifier(threshold=citation_threshold).verify(raw, doc_chunks)
            verify_sec += time.perf_counter() - t_start
            return res

        def timed_retry_extractor(
            doc_chunks: Sequence[dict],
            failed_fields: Sequence[VerifiedField],
        ) -> dict[str, ExtractedField]:
            nonlocal retry_sec, retry_llm_calls, round_idx
            if cached_retry_rounds is not None and round_idx < len(cached_retry_rounds):
                entry_round = cached_retry_rounds[round_idx]
                round_idx += 1
                retry_sec += float(entry_round.get("seconds") or 0.0)
                retry_llm_calls += int(entry_round.get("llm_calls") or 1)
                return {
                    k: ExtractedField.model_validate(v)
                    for k, v in entry_round["fields"].items()
                }
            if not live_retry:
                # Không gọi live nếu chưa có cache retry -> giữ nguyên giá trị cũ để kết thúc
                round_idx += 1
                return {}

            t_start = time.perf_counter()
            retried, raw_outs = extract_retry_fields(
                doc_chunks,
                failed_fields,
                client=llm_client,
                model=model,
                temperature=temperature,
                num_ctx=num_ctx,
            )
            elapsed = time.perf_counter() - t_start
            retry_sec += elapsed
            retry_llm_calls += max(1, len(raw_outs))
            recorded_rounds.append(
                {
                    "round": round_idx + 1,
                    "seconds": round(elapsed, 4),
                    "llm_calls": max(1, len(raw_outs)),
                    "fields": {k: v.model_dump(mode="json") for k, v in retried.items()},
                }
            )
            round_idx += 1
            return retried

        graph = build_contract_audit_graph(
            parser=cached_parser,
            extractor=cached_extractor,
            retry_extractor=timed_retry_extractor,
            verifier=timed_verifier,
            reconciliation_engine=ReconciliationEngine(
                name_match_threshold=name_match_threshold,
                name_score_margin=name_score_margin,
            ),
            config=AgentConfig(
                enable_verifier=enable_verifier,
                enable_retry=enable_retry,
                max_retries=max_retries,
            ),
        )
        final_state = graph.invoke(make_initial_state(entry["contract_path"]))

        if recorded_rounds and not retry_cache_file.is_file():
            retry_cache_file.parent.mkdir(parents=True, exist_ok=True)
            retry_cache_file.write_text(
                json.dumps({"file": fname, "rounds": recorded_rounds}, ensure_ascii=False, indent=2) + "\n",
                encoding="utf-8",
            )

        verified_fields: list[VerifiedField] = final_state.get("verified_fields", [])
        audit_items = final_state.get("audit_items", [])
        actual_overall = final_state.get("overall_result")
        actual_errors = sorted({item.error_type for item in audit_items})

        truth = entry["truth"]
        field_rows: list[dict[str, Any]] = []
        if truth is not None:
            for vf in verified_fields:
                cls = classify_field_result(
                    vf.name,
                    truth["fields"].get(vf.name),
                    vf.value,
                    vf.status,
                    enable_verifier,
                )
                field_rows.append({"file": fname, "field_name": vf.name, **cls})

        per_file_results.append(
            {
                "split": split,
                "file": fname,
                "template": truth.get("template") if truth else None,
                "template_seen_in_dev": truth.get("template_seen_in_dev", True) if truth else True,
                "conflicting_info": truth.get("conflicting_info", False) if truth else False,
                "expected_overall_result": truth["expected_overall_result"] if truth else None,
                "actual_overall_result": actual_overall,
                "expected_audit_error_types": sorted(truth["expected_audit_error_types"]) if truth else [],
                "actual_audit_error_types": actual_errors,
                "parse_seconds": round(parse_sec, 4),
                "extract_seconds": round(extract_sec, 4),
                "verify_seconds": round(verify_sec, 4),
                "retry_seconds": round(retry_sec, 4),
                "total_seconds": round(parse_sec + extract_sec + verify_sec + retry_sec, 4),
                "llm_calls": max(1, len(cached.get("raw_outputs") or [])) + retry_llm_calls,
                "retry_count": int(final_state.get("retry_count") or 0),
                "fields": [vf.model_dump(mode="json") for vf in verified_fields],
                "audit_items": [item.model_dump(mode="json") for item in audit_items],
                "field_eval_rows": field_rows,
                "error": None,
            }
        )

    return {
        "missing_cache_files": missing_cache_files,
        "files": per_file_results,
    }


def _summarize_splits(file_results: Sequence[dict[str, Any]]) -> dict[str, Any]:
    """Tính chỉ số tách riêng dev, test, test_seen, test_unseen và test_conflicting_info."""
    groups: dict[str, list[dict[str, Any]]] = {}
    for item in file_results:
        split = item["split"]
        groups.setdefault(split, []).append(item)
        if split == "test":
            sub_key = "test_seen" if item.get("template_seen_in_dev") else "test_unseen"
            groups.setdefault(sub_key, []).append(item)
            if item.get("conflicting_info"):
                groups.setdefault("test_conflicting", []).append(item)

    summaries: dict[str, Any] = {}
    for group_name, docs in groups.items():
        all_field_rows = [row for d in docs for row in d["field_eval_rows"]]
        summaries[group_name] = {
            "n_docs": len(docs),
            "field_metrics": compute_field_metrics(all_field_rows),
            "doc_metrics": compute_document_metrics(docs),
        }
    return summaries


def run_ablation_suite(
    *,
    entries: Sequence[dict[str, Any]],
    run_dir: Path,
    model: str,
    temperature: float,
    num_ctx: int | None,
    citation_threshold: float,
    name_match_threshold: float,
    name_score_margin: float,
    max_retries: int,
    live_retry: bool,
    timeout_seconds: float,
) -> dict[str, Any]:
    """Chạy 3 cấu hình ablation (a), (b), (c) và lưu kết quả tách riêng theo từng tập."""
    configs = [
        ("a_no_verifier", False, False, 0),
        ("b_verifier_no_retry", True, False, 0),
        ("c_verifier_retry", True, True, max_retries),
    ]

    split_buckets: dict[str, dict[str, Any]] = {}
    per_file_dump: dict[str, Any] = {}
    missing_warnings: list[str] = []

    for cfg_key, en_ver, en_ret, m_ret in configs:
        res = evaluate_single_configuration(
            entries=entries,
            model=model,
            temperature=temperature,
            num_ctx=num_ctx,
            enable_verifier=en_ver,
            enable_retry=en_ret,
            max_retries=m_ret,
            citation_threshold=citation_threshold,
            name_match_threshold=name_match_threshold,
            name_score_margin=name_score_margin,
            live_retry=live_retry,
            timeout_seconds=timeout_seconds,
        )
        if res["missing_cache_files"]:
            missing_warnings.extend(res["missing_cache_files"])

        per_file_dump[cfg_key] = res["files"]
        split_summary = _summarize_splits(res["files"])
        for split_name, metrics in split_summary.items():
            split_buckets.setdefault(split_name, {"n_docs": metrics["n_docs"]})
            split_buckets[split_name][cfg_key] = {
                "field_metrics": metrics["field_metrics"],
                "doc_metrics": metrics["doc_metrics"],
            }

    summary = {
        "missing_cache_files": sorted(set(missing_warnings)),
        "splits": split_buckets,
    }
    run_dir.mkdir(parents=True, exist_ok=True)
    (run_dir / "ablation_summary.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    (run_dir / "ablation_per_file.json").write_text(
        json.dumps(per_file_dump, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )

    csv_rows: list[dict[str, Any]] = []
    for split_name, split_data in split_buckets.items():
        for cfg_key, _, _, _ in configs:
            if cfg_key not in split_data:
                continue
            fm = split_data[cfg_key]["field_metrics"]
            dm = split_data[cfg_key]["doc_metrics"]
            csv_rows.append(
                {
                    "split": split_name,
                    "config": cfg_key,
                    "n_docs": split_data["n_docs"],
                    "precision": fm["precision"]["formatted"],
                    "coverage": fm["coverage"]["formatted"],
                    "sai_tin": fm["sai_tin_rate"]["formatted"],
                    "bat_oan": fm["bat_oan_rate"]["formatted"],
                    "bia_lot": fm["bia_lot_rate"]["formatted"],
                    "overall_match": dm["overall_accuracy"]["formatted"],
                    "audit_exact_match": dm["audit_exact_match"]["formatted"],
                    "clean_gia": dm["clean_gia"]["formatted"],
                    "bao_dong_gia": dm["bao_dong_gia"]["formatted"],
                    "median_total_s": dm["timing_seconds"]["total"]["median"],
                    "p90_total_s": dm["timing_seconds"]["total"]["p90"],
                    "total_llm_calls": dm["llm_calls"]["total"],
                }
            )

    if csv_rows:
        with (run_dir / "ablation_summary.csv").open("w", newline="", encoding="utf-8-sig") as fh:
            writer = csv.DictWriter(fh, fieldnames=list(csv_rows[0].keys()))
            writer.writeheader()
            writer.writerows(csv_rows)

    return summary


def run_grid_search_suite(
    *,
    entries: Sequence[dict[str, Any]],
    run_dir: Path,
    model: str,
    temperatures: Sequence[float],
    num_ctxs: Sequence[int | None],
    citation_thresholds: Sequence[float],
    name_thresholds: Sequence[float],
    name_margins: Sequence[float],
    max_retries_list: Sequence[int],
    include_no_verifier: bool = True,
    live_retry: bool = False,
    timeout_seconds: float = 300.0,
) -> list[dict[str, Any]]:
    """Vét cạn tổ hợp tham số bằng vòng lặp lồng nhau 2 tầng trên cache và xuất CSV xếp hạng."""
    rows: list[dict[str, Any]] = []

    for temp in temperatures:
        for ctx in num_ctxs:
            # 1. Tổ hợp tắt Verifier (nhanh, chỉ chạy theo name_match_threshold x name_score_margin)
            if include_no_verifier:
                for nt in name_thresholds:
                    for margin in name_margins:
                        res = evaluate_single_configuration(
                            entries=entries,
                            model=model,
                            temperature=temp,
                            num_ctx=ctx,
                            enable_verifier=False,
                            enable_retry=False,
                            max_retries=0,
                            citation_threshold=85.0,
                            name_match_threshold=nt,
                            name_score_margin=margin,
                            live_retry=False,
                            timeout_seconds=timeout_seconds,
                        )
                        if not res["files"]:
                            continue
                        _append_grid_rows(
                            rows,
                            res["files"],
                            temperature=temp,
                            num_ctx=ctx,
                            enable_verifier=False,
                            enable_retry=False,
                            max_retries=0,
                            citation_threshold=0.0,
                            name_match_threshold=nt,
                            name_score_margin=margin,
                        )

            # 2. Tổ hợp bật Verifier (vét cạn cit_threshold x name_threshold x margin x max_retries)
            for m_ret in max_retries_list:
                en_ret = m_ret > 0
                for ct in citation_thresholds:
                    for nt in name_thresholds:
                        for margin in name_margins:
                            res = evaluate_single_configuration(
                                entries=entries,
                                model=model,
                                temperature=temp,
                                num_ctx=ctx,
                                enable_verifier=True,
                                enable_retry=en_ret,
                                max_retries=m_ret,
                                citation_threshold=ct,
                                name_match_threshold=nt,
                                name_score_margin=margin,
                                live_retry=live_retry,
                                timeout_seconds=timeout_seconds,
                            )
                            if not res["files"]:
                                continue
                            _append_grid_rows(
                                rows,
                                res["files"],
                                temperature=temp,
                                num_ctx=ctx,
                                enable_verifier=True,
                                enable_retry=en_ret,
                                max_retries=m_ret,
                                citation_threshold=ct,
                                name_match_threshold=nt,
                                name_score_margin=margin,
                            )

    rows.sort(
        key=lambda r: (
            r["split"],
            -r["overall_accuracy"],
            -r["audit_exact_match"],
            -r["precision"],
            -r["coverage"],
            r["clean_gia_count"],
        )
    )

    run_dir.mkdir(parents=True, exist_ok=True)
    if rows:
        with (run_dir / "grid_search.csv").open("w", newline="", encoding="utf-8-sig") as fh:
            writer = csv.DictWriter(fh, fieldnames=list(rows[0].keys()))
            writer.writeheader()
            writer.writerows(rows)

    best_by_split: dict[str, Any] = {}
    for split_name in sorted({r["split"] for r in rows}):
        split_rows = [r for r in rows if r["split"] == split_name]
        if split_rows:
            best_by_split[split_name] = split_rows[0]

    (run_dir / "grid_search_summary.json").write_text(
        json.dumps(
            {"total_combinations": len(rows), "best_by_split": best_by_split},
            ensure_ascii=False,
            indent=2,
        )
        + "\n",
        encoding="utf-8",
    )
    return rows


def _append_grid_rows(
    rows: list[dict[str, Any]],
    file_results: Sequence[dict[str, Any]],
    *,
    temperature: float,
    num_ctx: int | None,
    enable_verifier: bool,
    enable_retry: bool,
    max_retries: int,
    citation_threshold: float,
    name_match_threshold: float,
    name_score_margin: float,
) -> None:
    summaries = _summarize_splits(file_results)
    for split_name in ("dev", "test"):
        if split_name not in summaries:
            continue
        fm = summaries[split_name]["field_metrics"]
        dm = summaries[split_name]["doc_metrics"]
        rows.append(
            {
                "split": split_name,
                "n_docs": summaries[split_name]["n_docs"],
                "temperature": temperature,
                "num_ctx": num_ctx if num_ctx is not None else "default",
                "enable_verifier": enable_verifier,
                "enable_retry": enable_retry,
                "max_retries": max_retries,
                "citation_threshold": citation_threshold,
                "name_match_threshold": name_match_threshold,
                "name_score_margin": name_score_margin,
                "overall_accuracy": round(dm["overall_accuracy"]["rate"], 4),
                "audit_exact_match": round(dm["audit_exact_match"]["rate"], 4),
                "precision": round(fm["precision"]["rate"], 4),
                "coverage": round(fm["coverage"]["rate"], 4),
                "bat_oan_rate": round(fm["bat_oan_rate"]["rate"], 4),
                "clean_gia_count": dm["clean_gia"]["k"],
                "bao_dong_gia_count": dm["bao_dong_gia"]["k"],
                "total_llm_calls": dm["llm_calls"]["total"],
            }
        )


def run_stress_suite(
    *,
    entries: Sequence[dict[str, Any]],
    run_dir: Path,
    seed: int = 42,
) -> dict[str, Any]:
    """Chạy stress test verifier hoàn toàn bằng code thuần (không gọi LLM)."""
    parsed_docs: dict[str, list[dict[str, Any]]] = {}
    truths: list[dict[str, Any]] = []
    for entry in entries:
        truth = entry["truth"]
        if truth is None or not truth.get("gold_quotes"):
            continue
        parsed_docs[entry["file"]] = parse_document(entry["contract_path"])
        truths.append(truth)

    cases = build_stress_dataset(truths, parsed_docs, seed=seed)
    report = evaluate_stress_cases(cases, parsed_docs, thresholds=STRESS_THRESHOLDS)
    report["seed"] = seed

    run_dir.mkdir(parents=True, exist_ok=True)
    (run_dir / "stress_results.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )

    csv_rows: list[dict[str, Any]] = []
    for t_str, t_data in report["by_threshold"].items():
        row: dict[str, Any] = {
            "threshold": int(t_str),
            "overall_corruption_recall": t_data["overall_corruption_recall"]["formatted"],
            "semantic_and_structural_recall": t_data["semantic_and_structural_recall"]["formatted"],
            "control_false_positive": t_data["control_false_positive_rate"]["formatted"],
        }
        for ctype, stats in t_data["by_corruption_type"].items():
            row[ctype] = stats["formatted"]
        csv_rows.append(row)

    if csv_rows:
        with (run_dir / "stress_summary.csv").open("w", newline="", encoding="utf-8-sig") as fh:
            writer = csv.DictWriter(fh, fieldnames=list(csv_rows[0].keys()))
            writer.writeheader()
            writer.writerows(csv_rows)

    ref_missed = report["by_threshold"].get("85", {}).get("missed_cases", [])
    if ref_missed:
        with (run_dir / "stress_missed_at_85.csv").open("w", newline="", encoding="utf-8-sig") as fh:
            writer = csv.DictWriter(fh, fieldnames=list(ref_missed[0].keys()))
            writer.writeheader()
            writer.writerows(ref_missed)

    return report


def _is_scanned_pdf_error(error_msg: str | None) -> bool:
    if not error_msg:
        return False
    return "không có lớp văn bản đọc được" in error_msg


def _summarize_real_config(file_results: Sequence[dict[str, Any]]) -> dict[str, Any]:
    """Tổng hợp thống kê cho một cấu hình (a/b/c) trên tập hợp đồng thật."""
    from statistics import median

    status_counts = {
        "VERIFIED": 0,
        "QUOTE_NOT_FOUND": 0,
        "VALUE_NOT_IN_QUOTE": 0,
        "NOT_PRESENT": 0,
        "FAILED_DOC_FIELD": 0,
    }
    overall_counts = {
        "CLEAN": 0,
        "NEEDS_REVIEW": 0,
        "DISCREPANCY_FOUND": 0,
        "FAILED": 0,
    }
    times: list[float] = []
    context_overflow_files: list[str] = []
    total_retries = 0
    total_llm_calls = 0
    succeeded = 0

    for item in file_results:
        overall = item.get("actual_overall_result") or "FAILED"
        overall_counts[overall] = overall_counts.get(overall, 0) + 1
        total_retries += int(item.get("retry_count") or 0)
        total_llm_calls += int(item.get("llm_calls") or 0)
        if item.get("total_seconds") is not None:
            times.append(float(item["total_seconds"]))

        err = str(item.get("error") or "")
        if item.get("fields"):
            succeeded += 1
            for vf in item["fields"]:
                st = vf["status"]
                status_counts[st] = status_counts.get(st, 0) + 1
        else:
            status_counts["FAILED_DOC_FIELD"] += len(EXTRACTION_FIELD_NAMES)
            if "exceeds the available context size" in err or "BadRequestError" in err:
                context_overflow_files.append(item["file"])

    return {
        "n_total": len(file_results),
        "n_succeeded": succeeded,
        "n_failed": len(file_results) - succeeded,
        "context_overflow_files": context_overflow_files,
        "status_counts": status_counts,
        "overall_counts": overall_counts,
        "total_retries": total_retries,
        "total_llm_calls": total_llm_calls,
        "median_seconds": round(float(median(times)), 4) if times else None,
        "p90_seconds": round(float(percentile_nearest_rank(times, 90.0) or 0.0), 4) if times else None,
    }


def run_real_contracts_suite(
    *,
    entries: Sequence[dict[str, Any]],
    run_dir: Path,
    model: str,
    temperature: float,
    num_ctx: int | None,
    citation_threshold: float,
    name_match_threshold: float,
    name_score_margin: float,
    max_retries: int,
    live_retry: bool,
    timeout_seconds: float,
) -> list[dict[str, Any]]:
    """Chạy ablation cả 3 cấu hình (a, b, c) trên các hợp đồng thật hợp lệ (tự bỏ file PDF scan)."""
    if not entries:
        return []

    valid_entries: list[dict[str, Any]] = []
    skipped_scanned: list[dict[str, str]] = []
    for entry in entries:
        cached = _load_cached_first_pass(
            entry=entry,
            model=model,
            temperature=temperature,
            num_ctx=num_ctx,
        )
        if cached is not None and cached.get("raw_extraction") is None and _is_scanned_pdf_error(cached.get("error")):
            skipped_scanned.append({"file": entry["file"], "reason": str(cached.get("error"))})
            continue
        if cached is None:
            try:
                parse_document(entry["contract_path"])
            except ValueError as err:
                if _is_scanned_pdf_error(str(err)):
                    skipped_scanned.append({"file": entry["file"], "reason": f"ValueError: {err}"})
                    continue
        valid_entries.append(entry)

    configs = [
        ("a_no_verifier", False, False, 0),
        ("b_verifier_no_retry", True, False, 0),
        ("c_verifier_retry", True, max_retries > 0, max_retries),
    ]

    ablation_configs: dict[str, Any] = {}
    per_file_by_config: dict[str, list[dict[str, Any]]] = {}
    for cfg_key, en_ver, en_ret, m_ret in configs:
        res = evaluate_single_configuration(
            entries=valid_entries,
            model=model,
            temperature=temperature,
            num_ctx=num_ctx,
            enable_verifier=en_ver,
            enable_retry=en_ret,
            max_retries=m_ret,
            citation_threshold=citation_threshold,
            name_match_threshold=name_match_threshold,
            name_score_margin=name_score_margin,
            live_retry=live_retry,
            timeout_seconds=timeout_seconds,
        )
        per_file_by_config[cfg_key] = res["files"]
        ablation_configs[cfg_key] = _summarize_real_config(res["files"])

    c_files = per_file_by_config.get("c_verifier_retry", [])
    rows: list[dict[str, Any]] = []
    for item in c_files:
        statuses = {vf["name"]: vf["status"] for vf in item["fields"]}
        rows.append(
            {
                "file": item["file"],
                "overall_result": item["actual_overall_result"],
                "retry_count": item["retry_count"],
                "llm_calls": item["llm_calls"],
                "total_seconds": item["total_seconds"],
                "verified_count": sum(1 for s in statuses.values() if s == "VERIFIED"),
                "audit_errors": ";".join(item["actual_audit_error_types"]) or "-",
                "error": item.get("error") or "",
            }
        )

    ablation_payload = {
        "skipped_scanned_files": skipped_scanned,
        "n_valid_contracts": len(valid_entries),
        "configs": ablation_configs,
        "per_file": per_file_by_config,
    }

    run_dir.mkdir(parents=True, exist_ok=True)
    (run_dir / "real_contracts_ablation.json").write_text(
        json.dumps(ablation_payload, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    (run_dir / "real_contracts_details.json").write_text(
        json.dumps(c_files, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )

    ablation_csv_rows: list[dict[str, Any]] = []
    for cfg_key, _, _, _ in configs:
        st = ablation_configs[cfg_key]
        sc = st["status_counts"]
        oc = st["overall_counts"]
        ablation_csv_rows.append(
            {
                "config": cfg_key,
                "n_valid": st["n_total"],
                "n_succeeded": st["n_succeeded"],
                "n_failed": st["n_failed"],
                "VERIFIED": sc["VERIFIED"],
                "QUOTE_NOT_FOUND": sc["QUOTE_NOT_FOUND"],
                "VALUE_NOT_IN_QUOTE": sc["VALUE_NOT_IN_QUOTE"],
                "NOT_PRESENT": sc["NOT_PRESENT"],
                "FAILED_DOC_FIELD": sc["FAILED_DOC_FIELD"],
                "DISCREPANCY_FOUND": oc["DISCREPANCY_FOUND"],
                "NEEDS_REVIEW": oc["NEEDS_REVIEW"],
                "CLEAN": oc["CLEAN"],
                "total_retries": st["total_retries"],
                "total_llm_calls": st["total_llm_calls"],
                "median_seconds": st["median_seconds"],
                "p90_seconds": st["p90_seconds"],
            }
        )

    with (run_dir / "real_contracts_ablation.csv").open("w", newline="", encoding="utf-8-sig") as fh:
        writer = csv.DictWriter(fh, fieldnames=list(ablation_csv_rows[0].keys()))
        writer.writeheader()
        writer.writerows(ablation_csv_rows)

    if rows:
        with (run_dir / "real_contracts_summary.csv").open("w", newline="", encoding="utf-8-sig") as fh:
            writer = csv.DictWriter(fh, fieldnames=list(rows[0].keys()))
            writer.writeheader()
            writer.writerows(rows)
    return rows


def generate_markdown_report(run_dir: Path) -> Path:
    """Tổng hợp báo cáo Markdown và sinh toàn bộ biểu đồ PNG vào <run_dir>/charts/."""
    meta_path = run_dir / "metadata.json"
    metadata = json.loads(meta_path.read_text(encoding="utf-8")) if meta_path.is_file() else {}

    ablation_path = run_dir / "ablation_summary.json"
    ablation = json.loads(ablation_path.read_text(encoding="utf-8")) if ablation_path.is_file() else None

    stress_path = run_dir / "stress_results.json"
    stress = json.loads(stress_path.read_text(encoding="utf-8")) if stress_path.is_file() else None

    grid_csv_path = run_dir / "grid_search.csv"
    grid_rows: list[dict[str, Any]] = []
    if grid_csv_path.is_file():
        with grid_csv_path.open("r", encoding="utf-8-sig") as fh:
            grid_rows = list(csv.DictReader(fh))
            for r in grid_rows:
                r["enable_verifier"] = r["enable_verifier"] == "True"
                r["enable_retry"] = r["enable_retry"] == "True"
                r["overall_accuracy"] = float(r["overall_accuracy"])
                r["audit_exact_match"] = float(r["audit_exact_match"])
                r["precision"] = float(r["precision"])
                r["coverage"] = float(r["coverage"])

    real_ablation_path = run_dir / "real_contracts_ablation.json"
    real_ablation = (
        json.loads(real_ablation_path.read_text(encoding="utf-8"))
        if real_ablation_path.is_file()
        else None
    )

    real_path = run_dir / "real_contracts_summary.csv"
    real_rows: list[dict[str, Any]] = []
    if real_path.is_file():
        with real_path.open("r", encoding="utf-8-sig") as fh:
            real_rows = list(csv.DictReader(fh))

    charts = generate_all_charts(
        run_dir,
        ablation_summary=ablation,
        grid_rows=grid_rows or None,
        stress_report=stress,
        real_ablation=real_ablation,
    )

    lines: list[str] = [
        f"# Báo cáo Đánh giá Hệ thống — Run `{run_dir.name}`",
        "",
        "## 1. Metadata thực nghiệm",
        "",
        f"- **Thời điểm:** `{metadata.get('timestamp', '-')}`",
        f"- **Git commit:** `{metadata.get('git_commit', '-')}`",
        f"- **Diff so với `eval-freeze` (`app/`):** `{metadata.get('eval_freeze_diff_app', '-')}`",
        f"- **Model:** `{metadata.get('model', '-')}` | `temperature={metadata.get('temperature', '-')}` | `num_ctx={metadata.get('num_ctx', '-')}`",
        f"- **Ngưỡng:** `CITATION_THRESHOLD={metadata.get('citation_threshold', '-')}`, `NAME_MATCH_THRESHOLD={metadata.get('name_match_threshold', '-')}`, `NAME_SCORE_MARGIN={metadata.get('name_score_margin', '-')}`, `MAX_RETRIES={metadata.get('max_retries', '-')}`",
        f"- **Phần cứng:** {metadata.get('hardware', HARDWARE_DESCRIPTION)}",
        f"- **Môi trường:** Python `{metadata.get('python_version', '-')}`, Ollama `{metadata.get('ollama_version', '-')}`",
        "",
    ]

    if ablation and ablation.get("splits"):
        lines.extend(["## 2. Kết quả Ablation (tách riêng theo từng tập)", ""])
        for split_name, split_data in ablation["splits"].items():
            lines.append(f"### Tập `{split_name}` (n={split_data.get('n_docs', 0)} hồ sơ)")
            lines.append("")
            lines.append("| Cấu hình | Precision (95% CI) | Coverage (95% CI) | SAI-TIN | Bắt oan | Bịa lọt | Overall Match | Audit Exact | Median / P90 (s) | LLM calls |")
            lines.append("|---|---|---|---|---|---|---|---|---|---|")
            for cfg_key in ("a_no_verifier", "b_verifier_no_retry", "c_verifier_retry"):
                if cfg_key not in split_data:
                    continue
                fm = split_data[cfg_key]["field_metrics"]
                dm = split_data[cfg_key]["doc_metrics"]
                t_med = dm["timing_seconds"]["total"]["median"]
                t_p90 = dm["timing_seconds"]["total"]["p90"]
                lines.append(
                    f"| `{cfg_key}` | {fm['precision']['formatted']} | {fm['coverage']['formatted']} | "
                    f"{fm['sai_tin_rate']['formatted']} | {fm['bat_oan_rate']['formatted']} | "
                    f"{fm['bia_lot_rate']['formatted']} | {dm['overall_accuracy']['formatted']} | "
                    f"{dm['audit_exact_match']['formatted']} | {t_med}s / {t_p90}s | {dm['llm_calls']['total']} |"
                )
            lines.append("")
            for cfg_key in ("a_no_verifier", "b_verifier_no_retry", "c_verifier_retry"):
                if cfg_key not in split_data:
                    continue
                dm = split_data[cfg_key]["doc_metrics"]
                cg = dm["clean_gia"]["files"]
                bg = dm["bao_dong_gia"]["files"]
                lines.append(f"- `{cfg_key}` — **CLEAN giả:** {cg or 'không có'} | **Báo động giả:** {bg or 'không có'}")
            lines.append("")

    if stress and stress.get("by_threshold"):
        lines.extend(["## 3. Stress Test Verifier (độ nhạy theo `CITATION_THRESHOLD`)", ""])
        lines.append("| Ngưỡng | Overall Corruption Recall | Semantic/Structural Recall | Control FP | Quote bịa | Value sai (other) | Value sai 1 số/ngày | Quote cắt cụt | Nhiễu 2% | Nhiễu 5% | Nhiễu 10% | Nhiễu 20% |")
        lines.append("|---:|---|---|---|---|---|---|---|---|---|---|---|")
        for t_str, td in stress["by_threshold"].items():
            bt = td["by_corruption_type"]
            lines.append(
                f"| {t_str} | {td['overall_corruption_recall']['formatted']} | "
                f"{td['semantic_and_structural_recall']['formatted']} | {td['control_false_positive_rate']['formatted']} | "
                f"{bt['fabricated_quote']['formatted']} | {bt['wrong_value_other_doc']['formatted']} | "
                f"{bt['wrong_value_1digit']['formatted']} | {bt['truncated_quote']['formatted']} | "
                f"{bt['char_noise_2']['formatted']} | {bt['char_noise_5']['formatted']} | "
                f"{bt['char_noise_10']['formatted']} | {bt['char_noise_20']['formatted']} |"
            )
        lines.append("")

    if grid_rows:
        lines.extend([f"## 4. Grid Search vét cạn ({len(grid_rows)} dòng kết quả)", ""])
        lines.append("Top 10 cấu hình theo từng tập (chi tiết đầy đủ xem `grid_search.csv`):")
        lines.append("")
        lines.append("| Split | Temp | Ctx | Verifier | Retry | MaxRet | CitThr | NameThr | Margin | Overall | AuditExact | Precision | Coverage |")
        lines.append("|---|---:|---:|---|---|---:|---:|---:|---:|---:|---:|---:|---:|")
        for r in grid_rows[:10]:
            lines.append(
                f"| {r['split']} | {r['temperature']} | {r['num_ctx']} | {r['enable_verifier']} | "
                f"{r['enable_retry']} | {r['max_retries']} | {r['citation_threshold']} | {r['name_match_threshold']} | "
                f"{r['name_score_margin']} | {r['overall_accuracy']:.1%} | {r['audit_exact_match']:.1%} | "
                f"{r['precision']:.1%} | {r['coverage']:.1%} |"
            )
        lines.append("")

    if real_ablation or real_rows:
        lines.extend(["## 5. Quan sát & Ablation trên hợp đồng thật (không có ground truth)", ""])
        if real_ablation:
            skipped = real_ablation.get("skipped_scanned_files", [])
            n_valid = real_ablation.get("n_valid_contracts", 0)
            lines.append(
                f"- Số hợp đồng thật hợp lệ đưa vào đánh giá: **{n_valid}** "
                f"(đã loại **{len(skipped)}** file PDF scan không có lớp văn bản)."
            )
            if skipped:
                skipped_desc = ", ".join(f"`{s['file']}` ({s['reason']})" for s in skipped)
                lines.append(f"- File bị loại: {skipped_desc}")
            lines.append("")
            cfg_labels = [
                ("a_no_verifier", "(a) Không Verifier"),
                ("b_verifier_no_retry", "(b) Verifier, không Retry"),
                ("c_verifier_retry", "(c) Verifier + Retry"),
            ]
            configs_data = real_ablation.get("configs", {})
            lines.append(
                "| Cấu hình | Thành công / Lỗi | VERIFIED | QUOTE_NOT_FOUND | VALUE_NOT_IN_QUOTE | "
                "NOT_PRESENT | Retry | LLM calls | Trung vị (s) | p90 (s) |"
            )
            lines.append("|---|---|---:|---:|---:|---:|---:|---:|---:|---:|")
            for cfg_key, cfg_label in cfg_labels:
                c = configs_data.get(cfg_key)
                if not c:
                    continue
                sc = c.get("status_counts", {})
                lines.append(
                    f"| {cfg_label} | {c.get('n_succeeded', 0)}/{c.get('n_failed', 0)} | "
                    f"{sc.get('VERIFIED', 0)} | {sc.get('QUOTE_NOT_FOUND', 0)} | "
                    f"{sc.get('VALUE_NOT_IN_QUOTE', 0)} | {sc.get('NOT_PRESENT', 0)} | "
                    f"{c.get('total_retries', 0)} | {c.get('total_llm_calls', 0)} | "
                    f"{c.get('median_seconds', 0):.2f} | {c.get('p90_seconds', 0):.2f} |"
                )
            lines.append("")

            # Bảng chi tiết từng file và so sánh (a) vs (b) vs (c)
            per_file = real_ablation.get("per_file", {})
            a_map = {r["file"]: r for r in per_file.get("a_no_verifier", [])}
            b_map = {r["file"]: r for r in per_file.get("b_verifier_no_retry", [])}
            c_list = per_file.get("c_verifier_retry", [])
            if c_list:
                lines.append(
                    "| File | (a) Không Verifier | (b) Verifier | (c) Verifier + Retry | "
                    "Retry (c) | LLM calls (c) | Thời gian (s) | Ghi chú / Lỗi |"
                )
                lines.append("|---|---|---|---|---:|---:|---:|---|")
                for rc in c_list:
                    fname = rc["file"]
                    ra = a_map.get(fname, {})
                    rb = b_map.get(fname, {})

                    def _fmt_res(item: dict[str, Any]) -> str:
                        if not item:
                            return "-"
                        if item.get("error"):
                            return f"FAILED"
                        flds = item.get("fields", [])
                        v_cnt = sum(1 for f in flds if f.get("status") == "VERIFIED")
                        return f"{item.get('actual_overall_result')} ({v_cnt}/{len(flds)} V)"

                    err_note = rc.get("error") or (
                        ", ".join(rc.get("actual_audit_error_types", [])) or "-"
                    )
                    lines.append(
                        f"| `{fname}` | {_fmt_res(ra)} | {_fmt_res(rb)} | {_fmt_res(rc)} | "
                        f"{rc.get('retry_count', 0)} | {rc.get('llm_calls', 0)} | "
                        f"{rc.get('total_seconds', 0):.2f} | {err_note} |"
                    )
                lines.append("")
        elif real_rows:
            lines.append("| File | Overall | Verified | Retry | LLM calls | Thời gian (s) | Audit errors | Lỗi |")
            lines.append("|---|---|---:|---:|---:|---:|---|---|")
            for r in real_rows:
                lines.append(
                    f"| `{r['file']}` | {r['overall_result']} | {r['verified_count']}/7 | {r['retry_count']} | "
                    f"{r['llm_calls']} | {r['total_seconds']} | {r['audit_errors']} | {r['error'] or '-'} |"
                )
            lines.append("")

    if charts:
        lines.extend(["## 6. Biểu đồ đã sinh", ""])
        for chart_path in charts:
            rel = chart_path.relative_to(run_dir).as_posix()
            lines.append(f"- `{rel}`")
            lines.append(f"  ![{chart_path.stem}]({rel})")
        lines.append("")

    report_path = run_dir / "report.md"
    report_path.write_text("\n".join(lines), encoding="utf-8")
    return report_path
