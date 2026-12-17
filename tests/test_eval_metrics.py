"""Unit test cho các hàm thuần đánh giá, Wilson CI, phân loại field và stress test."""

from app.extraction.schema import FieldStatus
from scripts.eval_metrics import (
    build_stress_dataset,
    classify_field_result,
    compute_document_metrics,
    compute_field_metrics,
    evaluate_stress_cases,
    is_field_correct,
    wilson_ci,
)


def test_wilson_ci_boundaries_and_known_values():
    rate, low, high = wilson_ci(0, 0)
    assert (rate, low, high) == (0.0, 0.0, 0.0)

    rate, low, high = wilson_ci(10, 10)
    assert rate == 1.0
    assert 0.70 < low < 0.75
    assert high == 1.0

    rate, low, high = wilson_ci(0, 10)
    assert rate == 0.0
    assert low == 0.0
    assert 0.25 < high < 0.30

    rate, low, high = wilson_ci(8, 10)
    assert abs(rate - 0.8) < 1e-9
    assert 0.49 < low < 0.50
    assert 0.94 < high < 0.95


def test_classify_field_result_all_categories():
    # Có GT -> ĐÚNG, SAI-TIN, BỊ CHẶN (bắt oan / bắt đúng), BỎ SÓT
    dung = classify_field_result("party_b_tax_code", "0310000001", "0310000001", FieldStatus.VERIFIED, True)
    assert dung["category"] == "DUNG"

    sai_tin = classify_field_result("party_b_tax_code", "0310000001", "0399999999", FieldStatus.VERIFIED, True)
    assert sai_tin["category"] == "SAI_TIN"

    bat_oan = classify_field_result("party_b_tax_code", "0310000001", "0310000001", FieldStatus.QUOTE_NOT_FOUND, True)
    assert bat_oan["category"] == "BI_CHAN"
    assert bat_oan["was_actually_correct"] is True

    bat_dung = classify_field_result("party_b_tax_code", "0310000001", "0399999999", FieldStatus.VALUE_NOT_IN_QUOTE, True)
    assert bat_dung["category"] == "BI_CHAN"
    assert bat_dung["was_actually_correct"] is False

    bo_sot = classify_field_result("party_b_tax_code", "0310000001", None, FieldStatus.NOT_PRESENT, True)
    assert bo_sot["category"] == "BO_SOT"

    # Khi tắt verifier (cấu hình a): mọi giá trị khác None đều là được báo cáo
    no_ver_wrong = classify_field_result("party_b_tax_code", "0310000001", "0399999999", FieldStatus.QUOTE_NOT_FOUND, False)
    assert no_ver_wrong["category"] == "SAI_TIN"

    # GT null -> ĐÚNG (null), BỊA bị chặn, BỊA bị lọt
    dung_null = classify_field_result("payment_terms", None, None, FieldStatus.NOT_PRESENT, True)
    assert dung_null["category"] == "DUNG_NULL"

    bia_chan = classify_field_result("payment_terms", None, "30 ngày", FieldStatus.QUOTE_NOT_FOUND, True)
    assert bia_chan["category"] == "BIA_BI_CHAN"

    bia_lot = classify_field_result("payment_terms", None, "30 ngày", FieldStatus.VERIFIED, True)
    assert bia_lot["category"] == "BIA_LOT"


def test_compute_field_and_document_metrics():
    rows = [
        {"field_name": "party_b_tax_code", **classify_field_result("party_b_tax_code", "0310000001", "0310000001", FieldStatus.VERIFIED, True)},
        {"field_name": "contract_value", **classify_field_result("contract_value", 500000000, "900.000.000 đồng", FieldStatus.VERIFIED, True)},
        {"field_name": "party_b_name", **classify_field_result("party_b_name", "Công ty TNHH An Phát", "Công ty TNHH An Phát", FieldStatus.QUOTE_NOT_FOUND, True)},
        {"field_name": "effective_date", **classify_field_result("effective_date", "2026-04-02", None, FieldStatus.NOT_PRESENT, True)},
        {"field_name": "payment_terms", **classify_field_result("payment_terms", None, "Bịa", FieldStatus.QUOTE_NOT_FOUND, True)},
    ]
    fm = compute_field_metrics(rows)
    assert fm["counts"]["DUNG"] == 1
    assert fm["counts"]["SAI_TIN"] == 1
    assert fm["counts"]["BI_CHAN_BAT_OAN"] == 1
    assert fm["counts"]["BO_SOT"] == 1
    assert fm["counts"]["BIA_BI_CHAN"] == 1
    assert fm["precision"]["k"] == 1 and fm["precision"]["n"] == 2
    assert fm["coverage"]["k"] == 1 and fm["coverage"]["n"] == 4

    docs = [
        {
            "file": "a.pdf",
            "expected_overall_result": "DISCREPANCY_FOUND",
            "actual_overall_result": "CLEAN",
            "expected_audit_error_types": ["IDENTITY_MISMATCH"],
            "actual_audit_error_types": [],
            "parse_seconds": 0.1,
            "extract_seconds": 10.0,
            "verify_seconds": 0.05,
            "retry_seconds": 0.0,
            "total_seconds": 10.15,
            "llm_calls": 1,
            "retry_count": 0,
        },
        {
            "file": "b.pdf",
            "expected_overall_result": "CLEAN",
            "actual_overall_result": "NEEDS_REVIEW",
            "expected_audit_error_types": [],
            "actual_audit_error_types": ["NEEDS_HUMAN_REVIEW"],
            "parse_seconds": 0.2,
            "extract_seconds": 20.0,
            "verify_seconds": 0.05,
            "retry_seconds": 5.0,
            "total_seconds": 25.25,
            "llm_calls": 2,
            "retry_count": 1,
        },
    ]
    dm = compute_document_metrics(docs)
    assert dm["clean_gia"]["files"] == ["a.pdf"]
    assert dm["bao_dong_gia"]["files"] == ["b.pdf"]
    assert dm["timing_seconds"]["total"]["median"] == 17.7
    assert dm["llm_calls"]["total"] == 3


def test_stress_corruption_is_deterministic_with_same_seed():
    truths = [
        {
            "file": "doc1.pdf",
            "fields": {
                "party_a_name": "Công ty TNHH Giải pháp Mekong",
                "party_b_name": "Công ty TNHH An Phát",
                "party_b_tax_code": "0310000001",
                "party_b_legal_representative": "Nguyễn Minh Anh",
                "contract_value": 500000000,
                "effective_date": "2026-04-02",
                "payment_terms": "Thanh toán trong vòng 15 ngày.",
            },
            "gold_quotes": {
                "party_a_name": "BÊN A: Công ty TNHH Giải pháp Mekong",
                "party_b_name": "BÊN B: Công ty TNHH An Phát",
                "party_b_tax_code": "Mã số thuế: 0310000001.",
                "party_b_legal_representative": "Người đại diện: Nguyễn Minh Anh.",
                "contract_value": "Giá trị hợp đồng: 500.000.000 đồng.",
                "effective_date": "Hôm nay, ngày 2 tháng 4 năm 2026, các bên gồm:",
                "payment_terms": "Thanh toán trong vòng 15 ngày.",
            },
        },
        {
            "file": "doc2.pdf",
            "fields": {
                "party_a_name": "Công ty TNHH Giải pháp Mekong",
                "party_b_name": "Công ty Cổ phần Bình Minh",
                "party_b_tax_code": "0310000002",
                "party_b_legal_representative": "Trần Quốc Bảo",
                "contract_value": 900000000,
                "effective_date": "2026-05-10",
                "payment_terms": "Thanh toán hai đợt.",
            },
            "gold_quotes": {
                "party_a_name": "BÊN A: Công ty TNHH Giải pháp Mekong",
                "party_b_name": "BÊN B: Công ty Cổ phần Bình Minh",
                "party_b_tax_code": "Mã số thuế: 0310000002.",
                "party_b_legal_representative": "Người đại diện: Trần Quốc Bảo.",
                "contract_value": "Giá trị hợp đồng: 900.000.000 đồng.",
                "effective_date": "Hôm nay, 10/05/2026, các bên gồm:",
                "payment_terms": "Thanh toán hai đợt.",
            },
        },
    ]
    parsed = {
        t["file"]: [{"chunk_id": idx, "page": 1, "text": q} for idx, q in enumerate(t["gold_quotes"].values())]
        for t in truths
    }
    cases_a = build_stress_dataset(truths, parsed, seed=42)
    cases_b = build_stress_dataset(truths, parsed, seed=42)
    assert [(c["tested_value"], c["tested_quote"]) for c in cases_a] == [
        (c["tested_value"], c["tested_quote"]) for c in cases_b
    ]

    stress_eval = evaluate_stress_cases(cases_a, parsed, thresholds=(85,))
    t85 = stress_eval["by_threshold"]["85"]
    assert t85["control_false_positive_rate"]["k"] == 0
    assert t85["by_corruption_type"]["fabricated_quote"]["k"] == t85["by_corruption_type"]["fabricated_quote"]["n"]
    # 12/14 trường (trừ 2 ca payment_terms so mờ ngưỡng 85 khi đổi 1 ký tự vẫn đạt >90%) phải bị bắt.
    assert t85["by_corruption_type"]["wrong_value_1digit"]["k"] >= 12
    missed_1digit = [
        m for m in t85["missed_cases"] if m["corruption_type"] == "wrong_value_1digit"
    ]
    assert all(m["field_name"] == "payment_terms" for m in missed_1digit)


def test_is_field_correct_handles_diverse_formats():
    assert is_field_correct("party_b_tax_code", "0310000001", "0310000001-001")
    assert is_field_correct("contract_value", 500000000, "500.000.000 đồng")
    assert is_field_correct("effective_date", "2026-08-15", "ngày 15 tháng 8 năm 2026")
    assert is_field_correct("party_b_name", "Công ty Cổ phần Bình Minh", "Cty CP Bình Minh")


def test_llm_env_settings_and_extra_body(monkeypatch):
    from types import SimpleNamespace
    from app.extraction.extractor import extract_fields
    from app.llm.client import get_llm_num_ctx, get_llm_temperature, get_llm_timeout_seconds

    monkeypatch.setenv("LLM_TEMPERATURE", "0.2")
    monkeypatch.setenv("LLM_NUM_CTX", "8192")
    monkeypatch.setenv("LLM_TIMEOUT_SECONDS", "450")

    assert get_llm_temperature() == 0.2
    assert get_llm_num_ctx() == 8192
    assert get_llm_timeout_seconds() == 450.0

    captured: dict = {}

    class _FakeCompletions:
        def create(self, **kwargs):
            captured.update(kwargs)
            content = (
                '{"party_a_name":{"value":null,"quote":null},'
                '"party_b_name":{"value":null,"quote":null},'
                '"party_b_tax_code":{"value":null,"quote":null},'
                '"party_b_legal_representative":{"value":null,"quote":null},'
                '"contract_value":{"value":null,"quote":null},'
                '"effective_date":{"value":null,"quote":null},'
                '"payment_terms":{"value":null,"quote":null}}'
            )
            return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content=content))])

    fake_client = SimpleNamespace(chat=SimpleNamespace(completions=_FakeCompletions()))
    extract_fields([{"chunk_id": 0, "page": 1, "text": "test"}], client=fake_client, model="m")
    assert captured["temperature"] == 0.2
    assert captured["extra_body"] == {"options": {"num_ctx": 8192}}


def test_eval_runner_ablation_grid_search_and_charts_on_temp_cache(tmp_path, monkeypatch):
    import json
    from pathlib import Path
    from scripts import eval_runner

    monkeypatch.setattr(eval_runner, "EVAL_ROOT_DIR", tmp_path / "eval")
    monkeypatch.setattr(eval_runner, "EVAL_CACHE_DIR", tmp_path / "eval" / "cache")

    dev_entries = eval_runner.load_dataset_entries("dev", limit=2)
    assert len(dev_entries) == 2

    # Tạo cache first-pass giả lập từ gold_quotes để kiểm tra toàn bộ pipeline offline + vẽ biểu đồ
    for entry in dev_entries:
        truth = entry["truth"]
        raw_ext = {
            fname: {
                "value": str(truth["fields"][fname]) if truth["fields"][fname] is not None else None,
                "quote": truth["gold_quotes"][fname],
            }
            for fname in eval_runner.EXTRACTION_FIELD_NAMES
        }
        cpath = eval_runner._first_pass_cache_path(
            model="mock-qwen",
            temperature=0.0,
            num_ctx=4096,
            split=entry["split"],
            file_name=entry["file"],
        )
        cpath.parent.mkdir(parents=True, exist_ok=True)
        cpath.write_text(
            json.dumps(
                {
                    "split": entry["split"],
                    "file": entry["file"],
                    "parse_seconds": 0.05,
                    "extract_seconds": 1.2,
                    "raw_outputs": ["{}"],
                    "raw_extraction": raw_ext,
                    "error": None,
                },
                ensure_ascii=False,
            ),
            encoding="utf-8",
        )

    run_dir = tmp_path / "eval" / "unit_run"
    meta = eval_runner.collect_metadata(
        run_id="unit_run",
        model="mock-qwen",
        temperature=0.0,
        num_ctx=4096,
        citation_threshold=85.0,
        name_match_threshold=90.0,
        name_score_margin=5.0,
        max_retries=2,
        dataset_entries=dev_entries,
    )
    run_dir.mkdir(parents=True, exist_ok=True)
    (run_dir / "metadata.json").write_text(json.dumps(meta, ensure_ascii=False), encoding="utf-8")

    stress = eval_runner.run_stress_suite(entries=dev_entries, run_dir=run_dir, seed=42)
    assert stress["total_cases"] > 0

    ablation = eval_runner.run_ablation_suite(
        entries=dev_entries,
        run_dir=run_dir,
        model="mock-qwen",
        temperature=0.0,
        num_ctx=4096,
        citation_threshold=85.0,
        name_match_threshold=90.0,
        name_score_margin=5.0,
        max_retries=2,
        live_retry=False,
        timeout_seconds=10.0,
    )
    assert ablation["splits"]["dev"]["c_verifier_retry"]["doc_metrics"]["overall_accuracy"]["rate"] == 1.0

    grid_rows = eval_runner.run_grid_search_suite(
        entries=dev_entries,
        run_dir=run_dir,
        model="mock-qwen",
        temperatures=[0.0],
        num_ctxs=[4096],
        citation_thresholds=[80.0, 85.0],
        name_thresholds=[85.0, 90.0],
        name_margins=[5.0],
        max_retries_list=[0, 1],
        live_retry=False,
    )
    assert len(grid_rows) > 0
    assert (run_dir / "grid_search.csv").is_file()

    report_md = eval_runner.generate_markdown_report(run_dir)
    assert report_md.is_file()
    charts = list((run_dir / "charts").glob("*.png"))
    assert len(charts) == 7


def test_run_extract_cache_retries_transient_error_but_skips_valid_cache(tmp_path, monkeypatch):
    import json
    from app.extraction.schema import ExtractedField, RawExtraction
    from scripts import eval_runner

    monkeypatch.setattr(eval_runner, "EVAL_ROOT_DIR", tmp_path / "eval")
    monkeypatch.setattr(eval_runner, "EVAL_CACHE_DIR", tmp_path / "eval" / "cache")

    dummy_pdf = tmp_path / "sample.pdf"
    dummy_pdf.write_bytes(b"%PDF-1.4")
    entries = [{"split": "test", "file": "sample.pdf", "contract_path": dummy_pdf, "truth": None}]

    cpath = eval_runner._first_pass_cache_path(
        model="mock-qwen",
        temperature=0.0,
        num_ctx=4096,
        split="test",
        file_name="sample.pdf",
    )
    cpath.parent.mkdir(parents=True, exist_ok=True)
    cpath.write_text(
        json.dumps(
            {
                "split": "test",
                "file": "sample.pdf",
                "raw_extraction": None,
                "error": "NotFoundError: model not found",
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )

    monkeypatch.setattr(eval_runner, "get_llm_client", lambda timeout=300.0: object())
    monkeypatch.setattr(
        eval_runner,
        "parse_document",
        lambda _p: [{"chunk_id": 0, "page": 1, "text": "test"}],
    )

    call_count = 0

    def fake_extract_fields(_chunks, **_kwargs):
        nonlocal call_count
        call_count += 1
        raw = RawExtraction(
            party_a_name=ExtractedField(value="A", quote="A"),
            party_b_name=ExtractedField(value="B", quote="B"),
            party_b_tax_code=ExtractedField(value="0310000001", quote="0310000001"),
            party_b_legal_representative=ExtractedField(value="Rep", quote="Rep"),
            contract_value=ExtractedField(value="100", quote="100"),
            effective_date=ExtractedField(value="01/01/2026", quote="01/01/2026"),
            payment_terms=ExtractedField(value="30 days", quote="30 days"),
        )
        return raw, ["{}"]

    monkeypatch.setattr(eval_runner, "extract_fields", fake_extract_fields)

    res1 = eval_runner.run_extract_cache(
        entries=entries,
        model="mock-qwen",
        temperature=0.0,
        num_ctx=4096,
        timeout_seconds=10.0,
    )
    assert res1 == {"total": 1, "from_cache": 0, "executed_llm": 1, "errors": 0}
    assert call_count == 1
    saved = json.loads(cpath.read_text(encoding="utf-8"))
    assert saved["error"] is None
    assert saved["raw_extraction"] is not None

    res2 = eval_runner.run_extract_cache(
        entries=entries,
        model="mock-qwen",
        temperature=0.0,
        num_ctx=4096,
        timeout_seconds=10.0,
    )
    assert res2 == {"total": 1, "from_cache": 1, "executed_llm": 0, "errors": 0}
    assert call_count == 1


def test_run_real_contracts_suite_skips_scanned_pdf_and_generates_9_charts(tmp_path, monkeypatch):
    import json
    from scripts import eval_runner

    monkeypatch.setattr(eval_runner, "EVAL_ROOT_DIR", tmp_path / "eval")
    monkeypatch.setattr(eval_runner, "EVAL_CACHE_DIR", tmp_path / "eval" / "cache")

    def _write_cache(file_name: str, payload: dict):
        p = eval_runner._first_pass_cache_path(
            model="mock-qwen",
            temperature=0.0,
            num_ctx=4096,
            split="real",
            file_name=file_name,
        )
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")

    # 1) PDF scan lỗi -> phải bị bỏ qua
    _write_cache(
        "contract_001.pdf",
        {
            "split": "real",
            "file": "contract_001.pdf",
            "raw_extraction": None,
            "error": "ValueError: PDF không có lớp văn bản đọc được: contract_001.pdf",
        },
    )
    # 2) Hợp đồng thật hợp lệ (có quote khớp 1 phần + 1 field sai quote để thấy khác biệt a vs b/c)
    _write_cache(
        "contract_002.pdf",
        {
            "split": "real",
            "file": "contract_002.pdf",
            "chunks": [
                {
                    "chunk_id": 0,
                    "page": 1,
                    "text": (
                        "Ben A: Cong ty Alpha. Ben B: Cong ty Beta. "
                        "Ma so thue: 0312345678. Nguoi dai dien: Nguyen Van A. "
                        "Gia tri hop dong: 100.000.000 dong. Hieu luc: 01/03/2026."
                    ),
                }
            ],
            "raw_extraction": {
                "party_a_name": {"value": "Cong ty Alpha", "quote": "Ben A: Cong ty Alpha."},
                "party_b_name": {"value": "Cong ty Beta", "quote": "Ben B: Cong ty Beta."},
                "party_b_tax_code": {"value": "0312345678", "quote": "Ma so thue: 0312345678."},
                "party_b_legal_representative": {"value": "Nguyen Van A", "quote": "Nguoi dai dien: Nguyen Van A."},
                "contract_value": {"value": "100.000.000 dong", "quote": "Gia tri hop dong: 100.000.000 dong."},
                "effective_date": {"value": "01/03/2026", "quote": "Hieu luc: 01/03/2026."},
                "payment_terms": {"value": "30 ngay", "quote": "Quote khong ton tai trong van ban"},
            },
            "parse_seconds": 0.1,
            "llm_seconds": 5.0,
            "llm_calls": 1,
            "error": None,
        },
    )
    # 3) Hợp đồng lỗi vượt context 4096
    _write_cache(
        "contract_009.docx",
        {
            "split": "real",
            "file": "contract_009.docx",
            "raw_extraction": None,
            "parse_seconds": 0.2,
            "llm_seconds": 0.3,
            "llm_calls": 1,
            "error": "BadRequestError: prompt exceeds the available context size",
        },
    )

    real_entries = [
        {"split": "real", "file": f, "contract_path": tmp_path / f, "truth": None}
        for f in ("contract_001.pdf", "contract_002.pdf", "contract_009.docx")
    ]
    monkeypatch.setattr(
        eval_runner,
        "parse_document",
        lambda p: [
            {
                "chunk_id": 0,
                "page": 1,
                "text": (
                    "Ben A: Cong ty Alpha. Ben B: Cong ty Beta. "
                    "Ma so thue: 0312345678. Nguoi dai dien: Nguyen Van A. "
                    "Gia tri hop dong: 100.000.000 dong. Hieu luc: 01/03/2026."
                ),
            }
        ],
    )
    run_dir = tmp_path / "eval" / "run_real_9charts"
    run_dir.mkdir(parents=True, exist_ok=True)

    rows = eval_runner.run_real_contracts_suite(
        entries=real_entries,
        run_dir=run_dir,
        model="mock-qwen",
        temperature=0.0,
        num_ctx=4096,
        citation_threshold=85.0,
        name_match_threshold=90.0,
        name_score_margin=5.0,
        max_retries=2,
        live_retry=False,
        timeout_seconds=10.0,
    )
    assert len(rows) == 2
    assert [r["file"] for r in rows] == ["contract_002.pdf", "contract_009.docx"]

    real_ablation = json.loads((run_dir / "real_contracts_ablation.json").read_text(encoding="utf-8"))
    assert real_ablation["n_valid_contracts"] == 2
    assert [s["file"] for s in real_ablation["skipped_scanned_files"]] == ["contract_001.pdf"]
    # Ở cấu hình (a) không verifier: 7/7 field của contract_002 được đánh dấu VERIFIED giả lập;
    # Ở (b)/(c): payment_terms bị chặn thành QUOTE_NOT_FOUND nên còn 6 VERIFIED + 1 QUOTE_NOT_FOUND
    assert real_ablation["configs"]["a_no_verifier"]["status_counts"]["VERIFIED"] == 7
    assert real_ablation["configs"]["b_verifier_no_retry"]["status_counts"]["VERIFIED"] == 6
    assert real_ablation["configs"]["b_verifier_no_retry"]["status_counts"]["QUOTE_NOT_FOUND"] == 1
    assert real_ablation["configs"]["c_verifier_retry"]["context_overflow_files"] == ["contract_009.docx"]
    assert (run_dir / "real_contracts_ablation.csv").is_file()

    # Chuẩn bị tối thiểu các file benchmark khác để kiểm tra sinh đủ 9 biểu đồ PNG
    _zero_rate = {"formatted": "0/12 (0.0%)", "rate": 0.0, "ci_low": 0.0, "ci_high": 0.25}
    (run_dir / "ablation_summary.json").write_text(
        json.dumps(
            {
                "splits": {
                    "dev": {
                        cfg: {
                            "field_metrics": {
                                "precision": {"formatted": "12/12 (100.0%)", "rate": 1.0, "ci_low": 0.75, "ci_high": 1.0},
                                "coverage": {"formatted": "12/12 (100.0%)", "rate": 1.0, "ci_low": 0.75, "ci_high": 1.0},
                                "sai_tin_rate": _zero_rate,
                                "bat_oan_rate": _zero_rate,
                                "bia_lot_rate": _zero_rate,
                                "counts": {
                                    "DUNG": 12,
                                    "SAI_TIN": 0,
                                    "BI_CHAN": 0,
                                    "BO_SOT": 0,
                                    "BIA_CHUA_CHAN": 0,
                                    "BIA_BI_CHAN": 0,
                                },
                                "non_null_gt_total": 12,
                                "per_field": {
                                    fname: {
                                        "counts": {"DUNG": 2, "SAI_TIN": 0, "BI_CHAN": 0, "BO_SOT": 0},
                                    }
                                    for fname in eval_runner.EXTRACTION_FIELD_NAMES
                                },
                            },
                            "doc_metrics": {
                                "overall_accuracy": {"formatted": "2/2 (100.0%)", "rate": 1.0, "ci_low": 0.3, "ci_high": 1.0},
                                "audit_exact_match": {"formatted": "2/2 (100.0%)", "rate": 1.0, "ci_low": 0.3, "ci_high": 1.0},
                                "timing_seconds": {"total": {"median": 4.2, "p90": 6.5}},
                                "llm_calls": {"total": 2},
                                "clean_gia": {"files": []},
                                "bao_dong_gia": {"files": []},
                            },
                            "n_docs": 2,
                        }
                        for cfg in ("a_no_verifier", "b_verifier_no_retry", "c_verifier_retry")
                    }
                }
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    (run_dir / "grid_search.csv").write_text(
        "split,temperature,num_ctx,citation_threshold,name_match_threshold,name_score_margin,max_retries,enable_verifier,enable_retry,overall_accuracy,audit_exact_match,precision,coverage\n"
        "dev,0.0,4096,85.0,90.0,5.0,2,True,True,1.0,1.0,1.0,1.0\n",
        encoding="utf-8",
    )
    def _stress_thr(tax_rate: float) -> dict:
        ctype = {
            k: {"k": 5, "n": 5, "rate": 1.0, "ci_low": 0.56, "ci_high": 1.0, "formatted": "5/5 (100.0%)"}
            for k in (
                "char_noise_2",
                "char_noise_5",
                "char_noise_10",
                "char_noise_20",
                "fabricated_quote",
                "wrong_value_other_doc",
                "wrong_value_1digit",
                "truncated_quote",
            )
        }
        ctype["control"] = {"k": 0, "n": 5, "rate": 0.0, "ci_low": 0.0, "ci_high": 0.43, "formatted": "0/5 (0.0%)"}
        return {
            "overall_corruption_recall": {"k": 9, "n": 10, "rate": 0.9, "ci_low": 0.6, "ci_high": 0.98, "formatted": "9/10 (90.0%)"},
            "semantic_and_structural_recall": {"k": 5, "n": 5, "rate": 1.0, "ci_low": 0.56, "ci_high": 1.0, "formatted": "5/5 (100.0%)"},
            "control_false_positive_rate": {"k": 0, "n": 5, "rate": 0.0, "ci_low": 0.0, "ci_high": 0.43, "formatted": "0/5 (0.0%)"},
            "by_corruption_type": ctype,
            "by_field": {
                "party_b_name": {"k": 5, "n": 5, "rate": 1.0, "ci_low": 0.56, "ci_high": 1.0, "formatted": "5/5 (100.0%)"},
                "party_b_tax_code": {"k": 4, "n": 5, "rate": tax_rate, "ci_low": 0.37, "ci_high": 0.96, "formatted": "4/5"},
            },
        }

    (run_dir / "stress_results.json").write_text(
        json.dumps({"by_threshold": {"85": _stress_thr(0.8), "95": _stress_thr(1.0)}}, ensure_ascii=False),
        encoding="utf-8",
    )

    md_path = eval_runner.generate_markdown_report(run_dir)
    md_text = md_path.read_text(encoding="utf-8")
    assert "contract_001.pdf" in md_text
    assert "Ablation trên hợp đồng thật" in md_text
    charts = sorted(p.name for p in (run_dir / "charts").glob("*.png"))
    assert len(charts) == 9
    assert "06_real_contracts_ablation.png" in charts
    assert "07_real_contracts_field_heatmap.png" in charts
    assert "08_stress_per_field_recall.png" in charts
    assert "09_dataset_difficulty_progression.png" in charts
