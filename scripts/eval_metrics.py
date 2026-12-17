"""Các hàm thuần tính chỉ số đánh giá, khoảng tin cậy Wilson 95% và stress-test verifier."""

from __future__ import annotations

import math
import random
import re
from collections.abc import Sequence
from datetime import date
from pathlib import Path
from statistics import median
from typing import Any

from app.extraction.schema import ExtractedField, FieldStatus, RawExtraction
from app.guardrails.citation_verifier import EXTRACTION_FIELD_NAMES, CitationVerifier
from app.guardrails.normalizers import (
    normalize_company_name,
    normalize_person_name,
    normalize_tax_code,
    normalize_text,
    parse_money,
    parse_vn_date,
)

FIELDS: tuple[str, ...] = EXTRACTION_FIELD_NAMES
STRESS_CORRUPTION_TYPES: tuple[str, ...] = (
    "control",
    "fabricated_quote",
    "char_noise_2",
    "char_noise_5",
    "char_noise_10",
    "char_noise_20",
    "wrong_value_other_doc",
    "wrong_value_1digit",
    "truncated_quote",
)
STRESS_THRESHOLDS: tuple[int, ...] = (70, 75, 80, 85, 90, 95)
Z_95 = 1.959963984540054


def wilson_ci(k: int, n: int, z: float = Z_95) -> tuple[float, float, float]:
    """Tính tỷ lệ k/n và khoảng tin cậy Wilson 95% bằng toán học thuần (không thêm thư viện)."""
    if n <= 0:
        return 0.0, 0.0, 0.0
    if k < 0 or k > n:
        raise ValueError(f"k phải nằm trong [0, n], nhận k={k}, n={n}")
    p = k / n
    z2 = z * z
    denom = 1.0 + z2 / n
    center = (p + z2 / (2.0 * n)) / denom
    half = (z * math.sqrt((p * (1.0 - p) + z2 / (4.0 * n)) / n)) / denom
    low = 0.0 if k == 0 else max(0.0, center - half)
    high = 1.0 if k == n else min(1.0, center + half)
    return p, low, high


def format_wilson(k: int, n: int) -> str:
    """Định dạng chuỗi k/n kèm tỷ lệ phần trăm và khoảng tin cậy Wilson 95%."""
    if n <= 0:
        return "0/0 (-)"
    p, low, high = wilson_ci(k, n)
    return f"{k}/{n} ({p * 100:.1f}% [CI95: {low * 100:.1f}%–{high * 100:.1f}%])"


def percentile_nearest_rank(values: Sequence[float], pct: float) -> float | None:
    """Tính phân vị (vd p90) theo phương pháp nearest-rank."""
    if not values:
        return None
    sorted_vals = sorted(float(v) for v in values)
    rank = max(1, math.ceil((pct / 100.0) * len(sorted_vals)))
    return sorted_vals[min(rank - 1, len(sorted_vals) - 1)]


def normalize_for_comparison(field_name: str, value: object) -> str | None:
    """Chuẩn hóa giá trị về dạng đồng nhất để so khớp với ground truth."""
    if value is None:
        return None
    text = str(value).strip()
    if not text or text.lower() in {"none", "null"}:
        return None

    if field_name == "party_b_tax_code":
        return normalize_tax_code(text) or normalize_text(text)
    if field_name == "contract_value":
        money = parse_money(text)
        return f"{money.amount} {money.currency}" if money is not None else normalize_text(text)
    if field_name == "effective_date":
        parsed_date = parse_vn_date(text)
        if parsed_date is not None:
            return parsed_date.isoformat()
        try:
            return date.fromisoformat(text).isoformat()
        except ValueError:
            return normalize_text(text)
    if field_name in {"party_a_name", "party_b_name"}:
        return normalize_company_name(text)
    if field_name == "party_b_legal_representative":
        return normalize_person_name(text)
    if field_name == "payment_terms":
        cleaned = normalize_text(text)
        cleaned = re.sub(r"^(?:thời hạn thanh toán|điều khoản thanh toán):\s*", "", cleaned)
        return cleaned.strip(" .;:")
    return normalize_text(text).strip(" .;:")


def is_field_correct(field_name: str, expected: object, actual: object) -> bool:
    """So sánh giá trị trích xuất với ground truth sau chuẩn hóa."""
    if expected is None:
        return actual is None or str(actual).strip().lower() in {"", "none", "null"}
    if actual is None:
        return False
    norm_exp = normalize_for_comparison(field_name, expected)
    norm_act = normalize_for_comparison(field_name, actual)
    if norm_exp == norm_act:
        return True
    if field_name == "payment_terms" and norm_exp and norm_act:
        return norm_act in norm_exp or norm_exp in norm_act
    return False


def classify_field_result(
    field_name: str,
    expected: object,
    predicted: object,
    status: FieldStatus,
    enable_verifier: bool,
) -> dict[str, Any]:
    """Phân loại kết quả ở mức field theo đúng đặc tả Tuần 7 (mục 4).

    "Được báo cáo":
    - Cấu hình (a) ENABLE_VERIFIER=false: mọi field LLM trả giá trị khác None.
    - Cấu hình (b) và (c) ENABLE_VERIFIER=true: chỉ field có status == VERIFIED.
    """
    has_pred = predicted is not None and str(predicted).strip().lower() not in {"", "none", "null"}
    is_reported = has_pred and (status == FieldStatus.VERIFIED if enable_verifier else True)

    if expected is not None:
        if not has_pred or status == FieldStatus.NOT_PRESENT:
            return {
                "category": "BO_SOT",
                "has_gt": True,
                "is_reported": False,
                "was_actually_correct": False,
            }
        gt_ok = is_field_correct(field_name, expected, predicted)
        if is_reported:
            return {
                "category": "DUNG" if gt_ok else "SAI_TIN",
                "has_gt": True,
                "is_reported": True,
                "was_actually_correct": gt_ok,
            }
        return {
            "category": "BI_CHAN",
            "has_gt": True,
            "is_reported": False,
            "was_actually_correct": gt_ok,
        }

    # Trường null trong ground truth
    if not has_pred or status == FieldStatus.NOT_PRESENT:
        return {
            "category": "DUNG_NULL",
            "has_gt": False,
            "is_reported": False,
            "was_actually_correct": True,
        }
    return {
        "category": "BIA_LOT" if is_reported else "BIA_BI_CHAN",
        "has_gt": False,
        "is_reported": is_reported,
        "was_actually_correct": False,
    }


def _rate_entry(k: int, n: int) -> dict[str, Any]:
    p, low, high = wilson_ci(k, n)
    return {
        "k": k,
        "n": n,
        "rate": round(p, 6),
        "ci_low": round(low, 6),
        "ci_high": round(high, 6),
        "formatted": format_wilson(k, n),
    }


def compute_field_metrics(field_rows: Sequence[dict[str, Any]]) -> dict[str, Any]:
    """Tổng hợp các chỉ số mức field kèm khoảng tin cậy Wilson 95%."""
    counts = {
        "DUNG": 0,
        "SAI_TIN": 0,
        "BI_CHAN": 0,
        "BI_CHAN_BAT_OAN": 0,
        "BI_CHAN_BAT_DUNG": 0,
        "BO_SOT": 0,
        "DUNG_NULL": 0,
        "BIA_BI_CHAN": 0,
        "BIA_LOT": 0,
    }
    per_field: dict[str, dict[str, int]] = {
        name: {k: 0 for k in counts} for name in FIELDS
    }

    for row in field_rows:
        cat = row["category"]
        fname = row["field_name"]
        counts[cat] += 1
        if fname in per_field:
            per_field[fname][cat] += 1
        if cat == "BI_CHAN":
            if row.get("was_actually_correct"):
                counts["BI_CHAN_BAT_OAN"] += 1
                if fname in per_field:
                    per_field[fname]["BI_CHAN_BAT_OAN"] += 1
            else:
                counts["BI_CHAN_BAT_DUNG"] += 1
                if fname in per_field:
                    per_field[fname]["BI_CHAN_BAT_DUNG"] += 1

    non_null_gt = counts["DUNG"] + counts["SAI_TIN"] + counts["BI_CHAN"] + counts["BO_SOT"]
    null_gt = counts["DUNG_NULL"] + counts["BIA_BI_CHAN"] + counts["BIA_LOT"]
    reported_non_null = counts["DUNG"] + counts["SAI_TIN"]
    reported_all = reported_non_null + counts["BIA_LOT"]
    bia_total = counts["BIA_BI_CHAN"] + counts["BIA_LOT"]

    per_field_metrics: dict[str, Any] = {}
    for fname, fc in per_field.items():
        f_non_null = fc["DUNG"] + fc["SAI_TIN"] + fc["BI_CHAN"] + fc["BO_SOT"]
        f_rep = fc["DUNG"] + fc["SAI_TIN"]
        per_field_metrics[fname] = {
            "counts": fc,
            "precision": _rate_entry(fc["DUNG"], f_rep),
            "coverage": _rate_entry(fc["DUNG"], f_non_null),
            "bat_oan": _rate_entry(fc["BI_CHAN_BAT_OAN"], f_non_null),
        }

    return {
        "counts": counts,
        "non_null_gt_total": non_null_gt,
        "null_gt_total": null_gt,
        "precision": _rate_entry(counts["DUNG"], reported_non_null),
        "precision_including_bia_lot": _rate_entry(counts["DUNG"], reported_all),
        "coverage": _rate_entry(counts["DUNG"], non_null_gt),
        "sai_tin_rate": _rate_entry(counts["SAI_TIN"], non_null_gt),
        "bat_oan_rate": _rate_entry(counts["BI_CHAN_BAT_OAN"], non_null_gt),
        "bo_sot_rate": _rate_entry(counts["BO_SOT"], non_null_gt),
        "bia_total_rate": _rate_entry(bia_total, null_gt),
        "bia_lot_rate": _rate_entry(counts["BIA_LOT"], null_gt),
        "per_field": per_field_metrics,
    }


def compute_document_metrics(doc_rows: Sequence[dict[str, Any]]) -> dict[str, Any]:
    """Tính chỉ số mức tài liệu (overall_result, audit_error_types, CLEAN giả, báo động giả, độ trễ)."""
    n_docs = len(doc_rows)
    overall_match = 0
    audit_exact = 0
    audit_subset = 0
    clean_gia_files: list[str] = []
    bao_dong_gia_files: list[str] = []
    discrepancy_expected_total = 0
    clean_expected_total = 0

    parse_times: list[float] = []
    extract_times: list[float] = []
    verify_times: list[float] = []
    retry_times: list[float] = []
    total_times: list[float] = []
    llm_calls_list: list[int] = []
    retry_counts: list[int] = []

    for doc in doc_rows:
        exp_overall = doc["expected_overall_result"]
        act_overall = doc["actual_overall_result"]
        exp_errors = set(doc["expected_audit_error_types"])
        act_errors = set(doc["actual_audit_error_types"])

        if act_overall == exp_overall:
            overall_match += 1
        if act_errors == exp_errors:
            audit_exact += 1
        if exp_errors.issubset(act_errors):
            audit_subset += 1

        if exp_overall == "DISCREPANCY_FOUND":
            discrepancy_expected_total += 1
            if act_overall == "CLEAN":
                clean_gia_files.append(doc["file"])
        if exp_overall == "CLEAN":
            clean_expected_total += 1
            if act_overall in {"DISCREPANCY_FOUND", "NEEDS_REVIEW"}:
                bao_dong_gia_files.append(doc["file"])

        for key, bucket in (
            ("parse_seconds", parse_times),
            ("extract_seconds", extract_times),
            ("verify_seconds", verify_times),
            ("retry_seconds", retry_times),
            ("total_seconds", total_times),
        ):
            val = doc.get(key)
            if val is not None:
                bucket.append(float(val))
        llm_calls_list.append(int(doc.get("llm_calls", 0)))
        retry_counts.append(int(doc.get("retry_count", 0)))

    def _timing_stats(vals: Sequence[float]) -> dict[str, float | None]:
        if not vals:
            return {"median": None, "p90": None}
        return {
            "median": round(float(median(vals)), 4),
            "p90": round(float(percentile_nearest_rank(vals, 90.0) or 0.0), 4),
        }

    return {
        "total_docs": n_docs,
        "overall_accuracy": _rate_entry(overall_match, n_docs),
        "audit_exact_match": _rate_entry(audit_exact, n_docs),
        "audit_subset_match": _rate_entry(audit_subset, n_docs),
        "clean_gia": {
            **_rate_entry(len(clean_gia_files), discrepancy_expected_total),
            "files": clean_gia_files,
        },
        "bao_dong_gia": {
            **_rate_entry(len(bao_dong_gia_files), clean_expected_total),
            "files": bao_dong_gia_files,
        },
        "timing_seconds": {
            "parse": _timing_stats(parse_times),
            "extract": _timing_stats(extract_times),
            "verify": _timing_stats(verify_times),
            "retry": _timing_stats(retry_times),
            "total": _timing_stats(total_times),
        },
        "llm_calls": {
            "total": sum(llm_calls_list),
            "mean": round(sum(llm_calls_list) / n_docs, 3) if n_docs else 0.0,
            "median": float(median(llm_calls_list)) if llm_calls_list else 0.0,
        },
        "retry_count": {
            "total": sum(retry_counts),
            "mean": round(sum(retry_counts) / n_docs, 3) if n_docs else 0.0,
            "median": float(median(retry_counts)) if retry_counts else 0.0,
        },
    }


def _apply_char_noise(text: str, ratio: float, rng: random.Random) -> str:
    """Tạo nhiễu ký tự (thay/xóa/chèn) có kiểm soát theo tỷ lệ phần trăm."""
    if not text or ratio <= 0:
        return text
    chars = list(text)
    n_ops = max(1, round(len(chars) * ratio))
    alphabet = "abcdefghijklmnopqrstuvwxyz0123456789.,:/-"
    for _ in range(n_ops):
        if not chars:
            break
        op = rng.choice(("substitute", "delete", "insert"))
        idx = rng.randrange(len(chars))
        if op == "substitute":
            old = chars[idx]
            candidates = [c for c in alphabet if c != old.lower()]
            chars[idx] = rng.choice(candidates)
        elif op == "delete" and len(chars) > 3:
            chars.pop(idx)
        else:
            chars.insert(idx, rng.choice(alphabet))
    return "".join(chars)


def _mutate_one_digit_or_char(field_name: str, value: str, rng: random.Random) -> str:
    """Làm sai lệch đúng 1 chữ số (MST, tiền, ngày) hoặc 1 từ/ký tự với tên và điều khoản."""
    if field_name == "party_b_tax_code":
        digits = [i for i, ch in enumerate(value) if ch.isdigit()]
        if digits:
            pos = digits[-1]
            new_d = str((int(value[pos]) + 1) % 10)
            return value[:pos] + new_d + value[pos + 1 :]
    if field_name == "contract_value":
        digits = [i for i, ch in enumerate(value) if ch.isdigit() and ch != "0"]
        if not digits:
            digits = [i for i, ch in enumerate(value) if ch.isdigit()]
        if digits:
            pos = digits[0]
            new_d = str((int(value[pos]) + 2) % 9 + 1)
            return value[:pos] + new_d + value[pos + 1 :]
    if field_name == "effective_date":
        parsed = parse_vn_date(value)
        if parsed is not None:
            new_day = 2 if parsed.day == 1 else parsed.day - 1
            return parsed.replace(day=new_day).strftime("%d/%m/%Y")
    # Với tên công ty, người đại diện, payment_terms: đổi 1 ký tự chữ
    letters = [i for i, ch in enumerate(value) if ch.isalpha()]
    if letters:
        pos = letters[len(letters) // 2]
        replacement = "x" if value[pos].lower() != "x" else "y"
        return value[:pos] + replacement + value[pos + 1 :]
    return f"{value} X"


def _truncate_quote_removing_value(quote: str, value: str) -> str:
    """Cắt cụt đoạn trích dẫn để làm mất phần chứa giá trị (nhưng giữ phần nhãn/ngữ cảnh)."""
    if ":" in quote:
        prefix = quote.split(":", 1)[0] + ":"
        if len(prefix) >= 4 and normalize_text(value) not in normalize_text(prefix):
            return prefix
    half = max(4, len(quote) // 2)
    head = quote[:half].strip()
    if head and normalize_text(value) not in normalize_text(head):
        return head
    tail = quote[-half:].strip()
    if tail and normalize_text(value) not in normalize_text(tail):
        return tail
    return quote[: max(3, len(quote) // 3)].strip()


def _format_gt_value_for_extraction(field_name: str, raw_val: Any) -> str | None:
    """Đưa giá trị từ ground truth về dạng text hợp lệ cho synthetic RawExtraction."""
    if raw_val is None:
        return None
    if field_name == "contract_value" and isinstance(raw_val, (int, float)):
        return f"{int(raw_val):,}".replace(",", ".") + " đồng"
    if field_name == "effective_date":
        try:
            d = date.fromisoformat(str(raw_val))
            return d.strftime("%d/%m/%Y")
        except ValueError:
            return str(raw_val)
    return str(raw_val)


def build_stress_dataset(
    truth_entries: Sequence[dict[str, Any]],
    parsed_docs: dict[str, list[dict[str, Any]]],
    seed: int = 42,
) -> list[dict[str, Any]]:
    """Sinh tập trường tổng hợp sạch và các biến thể làm hỏng có kiểm soát với seed cố định."""
    rng = random.Random(seed)

    # Thu thập pool câu và giá trị từ các tài liệu khác nhau
    doc_sentences: dict[str, list[str]] = {}
    field_value_pool: dict[str, list[tuple[str, str]]] = {name: [] for name in FIELDS}
    valid_truths: list[dict[str, Any]] = []

    for truth in truth_entries:
        fname = truth["file"]
        gold_quotes = truth.get("gold_quotes") or {}
        if fname not in parsed_docs or not gold_quotes:
            continue
        valid_truths.append(truth)
        doc_sentences[fname] = [
            str(chunk["text"]).strip()
            for chunk in parsed_docs[fname]
            if str(chunk.get("text") or "").strip()
        ]
        for field_name in FIELDS:
            raw_val = truth["fields"].get(field_name)
            formatted_val = _format_gt_value_for_extraction(field_name, raw_val)
            if formatted_val is not None:
                field_value_pool[field_name].append((fname, formatted_val))

    cases: list[dict[str, Any]] = []
    for truth in valid_truths:
        fname = truth["file"]
        gold_quotes: dict[str, str | None] = truth["gold_quotes"]
        this_doc_norm = normalize_text(" ".join(doc_sentences.get(fname, [])))
        other_sentences = [
            sent
            for other_file, sents in doc_sentences.items()
            if other_file != fname
            for sent in sents
            if len(sent) >= 12 and normalize_text(sent) not in this_doc_norm
        ]

        # Tạo RawExtraction sạch gốc để ghép từng trường biến thể
        clean_fields: dict[str, ExtractedField] = {}
        for field_name in FIELDS:
            val_str = _format_gt_value_for_extraction(field_name, truth["fields"].get(field_name))
            q_str = gold_quotes.get(field_name)
            clean_fields[field_name] = ExtractedField(
                value=val_str if q_str else None,
                quote=q_str if val_str is not None else None,
            )

        for field_name in FIELDS:
            base_field = clean_fields[field_name]
            if base_field.value is None or base_field.quote is None:
                continue

            # 1. Nhóm đối chứng sạch
            variants: list[tuple[str, ExtractedField, bool]] = [
                ("control", base_field, False),
            ]

            # 2. Quote bịa từ tài liệu khác (đảm bảo không vô tình trùng giá trị)
            safe_other_sents = [
                s
                for s in other_sentences
                if normalize_for_comparison(field_name, base_field.value) not in normalize_text(s)
            ]
            fab_quote = rng.choice(safe_other_sents or other_sentences or ["Điều khoản giả định không tồn tại."])
            variants.append(
                ("fabricated_quote", ExtractedField(value=base_field.value, quote=fab_quote), True)
            )

            # 3. Nhiễu ký tự 2%, 5%, 10%, 20%
            for pct_label, ratio in (
                ("char_noise_2", 0.02),
                ("char_noise_5", 0.05),
                ("char_noise_10", 0.10),
                ("char_noise_20", 0.20),
            ):
                noisy_q = _apply_char_noise(base_field.quote, ratio, rng)
                variants.append(
                    (pct_label, ExtractedField(value=base_field.value, quote=noisy_q), True)
                )

            # 4. Quote thật, value sai lấy từ tài liệu khác
            norm_base = normalize_for_comparison(field_name, base_field.value)
            other_vals = [
                val
                for src_file, val in field_value_pool[field_name]
                if src_file != fname and normalize_for_comparison(field_name, val) != norm_base
            ]
            if other_vals:
                wrong_other_val = rng.choice(other_vals)
            else:
                wrong_other_val = _mutate_one_digit_or_char(field_name, base_field.value, rng)
            variants.append(
                ("wrong_value_other_doc", ExtractedField(value=wrong_other_val, quote=base_field.quote), True)
            )

            # 5. Quote thật, value sai 1 chữ số / 1 ngày / 1 ký tự
            mutated_val = _mutate_one_digit_or_char(field_name, base_field.value, rng)
            variants.append(
                ("wrong_value_1digit", ExtractedField(value=mutated_val, quote=base_field.quote), True)
            )

            # 6. Quote bị cắt cụt làm mất phần chứa value
            trunc_q = _truncate_quote_removing_value(base_field.quote, base_field.value)
            variants.append(
                ("truncated_quote", ExtractedField(value=base_field.value, quote=trunc_q), True)
            )

            for ctype, mutated_field, is_corrupted in variants:
                payload = {k: clean_fields[k] for k in FIELDS}
                payload[field_name] = mutated_field
                raw_ext = RawExtraction(**payload)
                cases.append(
                    {
                        "file": fname,
                        "field_name": field_name,
                        "corruption_type": ctype,
                        "is_corrupted": is_corrupted,
                        "raw_extraction": raw_ext,
                        "original_value": base_field.value,
                        "original_quote": base_field.quote,
                        "tested_value": mutated_field.value,
                        "tested_quote": mutated_field.quote,
                    }
                )

    return cases


def evaluate_stress_cases(
    cases: Sequence[dict[str, Any]],
    parsed_docs: dict[str, list[dict[str, Any]]],
    thresholds: Sequence[int] = STRESS_THRESHOLDS,
) -> dict[str, Any]:
    """Chạy CitationVerifier trên các ca stress test ở nhiều ngưỡng CITATION_THRESHOLD."""
    by_threshold: dict[str, Any] = {}

    for threshold in thresholds:
        verifier = CitationVerifier(threshold=float(threshold))
        by_type: dict[str, dict[str, int]] = {
            ctype: {"caught": 0, "total": 0} for ctype in STRESS_CORRUPTION_TYPES
        }
        by_field: dict[str, dict[str, int]] = {
            fname: {"caught": 0, "total": 0} for fname in FIELDS
        }
        missed_cases: list[dict[str, Any]] = []
        control_false_positives: list[dict[str, Any]] = []

        for case in cases:
            fname = case["file"]
            target_field = case["field_name"]
            ctype = case["corruption_type"]
            chunks = parsed_docs[fname]
            verified = verifier.verify(case["raw_extraction"], chunks)
            vf = next(item for item in verified if item.name == target_field)
            is_caught = vf.status in {FieldStatus.QUOTE_NOT_FOUND, FieldStatus.VALUE_NOT_IN_QUOTE}

            by_type[ctype]["total"] += 1
            if is_caught:
                by_type[ctype]["caught"] += 1

            if case["is_corrupted"]:
                by_field[target_field]["total"] += 1
                if is_caught:
                    by_field[target_field]["caught"] += 1
                else:
                    missed_cases.append(
                        {
                            "file": fname,
                            "field_name": target_field,
                            "corruption_type": ctype,
                            "status": vf.status.value,
                            "match_score": vf.match_score,
                            "tested_value": case["tested_value"],
                            "tested_quote": case["tested_quote"],
                            "original_value": case["original_value"],
                            "original_quote": case["original_quote"],
                            "reason": _diagnose_stress_miss(ctype, vf.match_score, threshold),
                        }
                    )
            elif is_caught:
                control_false_positives.append(
                    {
                        "file": fname,
                        "field_name": target_field,
                        "status": vf.status.value,
                        "match_score": vf.match_score,
                        "quote": case["tested_quote"],
                    }
                )

        corrupted_caught = sum(v["caught"] for k, v in by_type.items() if k != "control")
        corrupted_total = sum(v["total"] for k, v in by_type.items() if k != "control")
        ctrl_caught = by_type["control"]["caught"]
        ctrl_total = by_type["control"]["total"]

        # Nhóm nhiễu ký tự riêng để thấy rõ ngưỡng chịu đựng nhưng có báo lỗi ở mức cao
        non_noise_caught = sum(
            v["caught"]
            for k, v in by_type.items()
            if k in {"fabricated_quote", "wrong_value_other_doc", "wrong_value_1digit", "truncated_quote"}
        )
        non_noise_total = sum(
            v["total"]
            for k, v in by_type.items()
            if k in {"fabricated_quote", "wrong_value_other_doc", "wrong_value_1digit", "truncated_quote"}
        )

        by_threshold[str(threshold)] = {
            "threshold": threshold,
            "overall_corruption_recall": _rate_entry(corrupted_caught, corrupted_total),
            "semantic_and_structural_recall": _rate_entry(non_noise_caught, non_noise_total),
            "control_false_positive_rate": _rate_entry(ctrl_caught, ctrl_total),
            "by_corruption_type": {
                ctype: _rate_entry(stats["caught"], stats["total"])
                for ctype, stats in by_type.items()
            },
            "by_field": {
                fname: _rate_entry(stats["caught"], stats["total"])
                for fname, stats in by_field.items()
            },
            "missed_cases": missed_cases,
            "control_false_positives": control_false_positives,
        }

    return {
        "thresholds": list(thresholds),
        "total_cases": len(cases),
        "by_threshold": by_threshold,
    }


def _diagnose_stress_miss(ctype: str, score: float | None, threshold: int) -> str:
    """Giải thích nguyên nhân dựa trên dữ liệu khi verifier không bắt được ca làm hỏng."""
    if ctype.startswith("char_noise"):
        return f"Điểm partial_ratio ({score}) vẫn >= ngưỡng {threshold} do nhiễu ký tự nhẹ chưa đủ hạ điểm dưới ngưỡng."
    if ctype == "truncated_quote":
        return f"Đoạn cắt cụt vẫn khớp vào đúng vị trí câu gốc trên toàn văn (score={score} >= {threshold}) nên bước 4 dùng lại đoạn gốc đầy đủ để kiểm value-in-quote."
    if ctype == "wrong_value_other_doc" or ctype == "wrong_value_1digit":
        return "Value sai trùng với một ứng viên khác có trong cùng đoạn gốc hoặc payment_terms so mờ đạt ngưỡng."
    return f"Khớp mờ đạt ngưỡng (score={score} >= {threshold})."
