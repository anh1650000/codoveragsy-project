"""Unit & integration test cho luồng Multi-Agent tuần tự, Targeted Retry và ConflictDetector."""

from types import SimpleNamespace

import pytest

from app.agent.graph import build_contract_audit_graph, make_initial_state
from app.agent.nodes import AgentConfig
from app.extraction.extractor import (
    extract_party_fields,
    extract_retry_fields,
    extract_terms_fields,
    merge_agent_extractions,
)
from app.extraction.schema import (
    ContractTermsExtraction,
    ExtractedField,
    FieldStatus,
    PartyExtraction,
)


def _sample_long_chunks() -> list[dict]:
    chunks = [
        {"chunk_id": 0, "page": 1, "text": "HỢP ĐỒNG CUNG CẤP DỊCH VỤ", "block_type": "heading"},
        {"chunk_id": 1, "page": 1, "text": "Hôm nay, ngày 01 tháng 03 năm 2026, các bên gồm:", "block_type": "paragraph"},
        {"chunk_id": 2, "page": 1, "text": "BÊN A: Công ty TNHH Giải pháp Mekong", "block_type": "paragraph"},
        {"chunk_id": 3, "page": 1, "text": "BÊN B: Công ty TNHH An Phát", "block_type": "paragraph"},
        {"chunk_id": 4, "page": 1, "text": "Mã số thuế: 0310000001.", "block_type": "paragraph"},
        {"chunk_id": 5, "page": 1, "text": "Người đại diện: Nguyễn Minh Anh.", "block_type": "paragraph"},
    ]
    for i in range(25):
        chunks.append(
            {
                "chunk_id": len(chunks),
                "page": 2 + i // 5,
                "text": f"Điều {i + 2}. Cam kết bảo mật thông tin và vận hành hệ thống phần mềm giai đoạn {i + 1}.",
                "block_type": "paragraph",
            }
        )
    chunks.extend(
        [
            {"chunk_id": len(chunks), "page": 8, "text": "Giá trị hợp đồng: 500.000.000 đồng.", "block_type": "table_row"},
            {
                "chunk_id": len(chunks) + 1,
                "page": 8,
                "text": "Bên A thanh toán trong vòng 15 ngày kể từ ngày nghiệm thu.",
                "block_type": "table_row",
            },
        ]
    )
    return chunks


def _make_party_extraction(**overrides: tuple[str | None, str | None]) -> PartyExtraction:
    defaults = {
        "party_a_name": ("Công ty TNHH Giải pháp Mekong", "BÊN A: Công ty TNHH Giải pháp Mekong"),
        "party_b_name": ("Công ty TNHH An Phát", "BÊN B: Công ty TNHH An Phát"),
        "party_b_tax_code": ("0310000001", "Mã số thuế: 0310000001."),
        "party_b_legal_representative": ("Nguyễn Minh Anh", "Người đại diện: Nguyễn Minh Anh."),
    }
    defaults.update(overrides)
    return PartyExtraction(**{k: ExtractedField(value=v, quote=q) for k, (v, q) in defaults.items()})


def _make_terms_extraction(**overrides: tuple[str | None, str | None]) -> ContractTermsExtraction:
    defaults = {
        "contract_value": ("500.000.000 đồng", "Giá trị hợp đồng: 500.000.000 đồng."),
        "effective_date": ("01/03/2026", "Hôm nay, ngày 01 tháng 03 năm 2026, các bên gồm:"),
        "payment_terms": (
            "Bên A thanh toán trong vòng 15 ngày kể từ ngày nghiệm thu.",
            "Bên A thanh toán trong vòng 15 ngày kể từ ngày nghiệm thu.",
        ),
    }
    defaults.update(overrides)
    return ContractTermsExtraction(**{k: ExtractedField(value=v, quote=q) for k, (v, q) in defaults.items()})


def test_multi_agent_sequential_order_and_clean_result():
    call_order: list[str] = []

    def mock_party(chunks):
        call_order.append("party")
        assert any("0310000001" in ch["text"] for ch in chunks)
        return _make_party_extraction()

    def mock_terms(chunks):
        call_order.append("terms")
        assert any("500.000.000 đồng" in ch["text"] for ch in chunks)
        return _make_terms_extraction()

    graph = build_contract_audit_graph(
        parser=lambda _p: _sample_long_chunks(),
        party_extractor=mock_party,
        terms_extractor=mock_terms,
        targeted_retry_extractor=lambda *_args: pytest.fail("Không được retry khi đã sạch"),
        config=AgentConfig(
            enable_verifier=True,
            enable_retry=True,
            max_retries=2,
            enable_multi_agent=True,
            enable_context_router=True,
            enable_conflict_detector=True,
        ),
    )

    result = graph.invoke(make_initial_state("long_clean.pdf", contract_id=10))

    assert call_order == ["party", "terms"]
    assert result["overall_result"] == "CLEAN"
    assert result["retry_count"] == 0
    assert result["routing_metrics"]["enabled"] is True
    assert [e["node"] for e in result["trace_log"]] == [
        "parse_node",
        "route_context_node",
        "party_extraction_node",
        "contract_terms_extraction_node",
        "merge_extractions_node",
        "verify_citation_node",
        "detect_conflicts_node",
        "reconcile_db_node",
        "generate_report_node",
    ]


def test_multi_agent_targeted_retry_calls_only_owning_agent_and_respects_max_retries():
    retried_calls: list[tuple[str, list[str]]] = []

    def mock_targeted_retry(agent_role, _chunks, failed_fields):
        retried_calls.append((agent_role, [vf.name for vf in failed_fields]))
        if agent_role == "terms":
            return {
                "contract_value": ExtractedField(
                    value="500.000.000 đồng",
                    quote="Giá trị hợp đồng: 500.000.000 đồng.",
                ),
                # Giả lập LLM cố trả thừa field không thuộc quyền sở hữu -> code merge phải bỏ qua.
                "party_b_tax_code": ExtractedField(value="9999999999", quote="bịa"),
            }
        return {}

    graph = build_contract_audit_graph(
        parser=lambda _p: _sample_long_chunks(),
        party_extractor=lambda _c: _make_party_extraction(),
        terms_extractor=lambda _c: _make_terms_extraction(
            contract_value=("900.000.000 đồng", "Quote bịa không có trong hợp đồng.")
        ),
        targeted_retry_extractor=mock_targeted_retry,
        config=AgentConfig(
            enable_verifier=True,
            enable_retry=True,
            max_retries=2,
            enable_multi_agent=True,
            enable_context_router=True,
            enable_conflict_detector=True,
        ),
    )

    result = graph.invoke(make_initial_state("retry_terms.pdf", contract_id=11))
    verified_map = {vf.name: vf for vf in result["verified_fields"]}

    # Chỉ gọi đúng contract_terms_extraction_agent ('terms'), không gọi lại 'party'.
    assert retried_calls == [("terms", ["contract_value"])]
    assert result["retry_count"] == 1
    assert verified_map["contract_value"].status == FieldStatus.VERIFIED
    assert verified_map["party_b_tax_code"].value == "0310000001"
    assert result["overall_result"] == "CLEAN"

    # Trường hợp lỗi xuyên suốt 2 lượt của cả 2 nhóm -> dừng đúng MAX_RETRIES=2 và chuyển NEEDS_REVIEW.
    always_fail_calls: list[str] = []

    def always_bad_retry(agent_role, _chunks, _failed):
        always_fail_calls.append(agent_role)
        if agent_role == "party":
            return {"party_b_tax_code": ExtractedField(value="0310000001", quote="Bịa")}
        return {"contract_value": ExtractedField(value="500 triệu", quote="Bịa")}

    graph_fail = build_contract_audit_graph(
        parser=lambda _p: _sample_long_chunks(),
        party_extractor=lambda _c: _make_party_extraction(party_b_tax_code=("0310000001", "Bịa")),
        terms_extractor=lambda _c: _make_terms_extraction(contract_value=("500 triệu", "Bịa")),
        targeted_retry_extractor=always_bad_retry,
        config=AgentConfig(
            enable_verifier=True,
            enable_retry=True,
            max_retries=2,
            enable_multi_agent=True,
            enable_context_router=False,
            enable_conflict_detector=True,
        ),
    )
    res_fail = graph_fail.invoke(make_initial_state("fail_max.pdf", contract_id=12))
    assert res_fail["retry_count"] == 2
    assert always_fail_calls == ["party", "terms", "party", "terms"]
    assert res_fail["overall_result"] == "NEEDS_REVIEW"
    assert any(item.error_type == "NEEDS_HUMAN_REVIEW" for item in res_fail["audit_items"])


def test_multi_agent_conflict_detector_prevents_false_clean():
    chunks = _sample_long_chunks()
    chunks.append(
        {
            "chunk_id": len(chunks),
            "page": 9,
            "text": "Ghi chú dự toán ban đầu từng ghi 350.000.000 đồng.",
            "block_type": "paragraph",
        }
    )

    graph = build_contract_audit_graph(
        parser=lambda _p: chunks,
        party_extractor=lambda _c: _make_party_extraction(),
        terms_extractor=lambda _c: _make_terms_extraction(),
        config=AgentConfig(
            enable_verifier=True,
            enable_retry=True,
            max_retries=2,
            enable_multi_agent=True,
            enable_context_router=False,
            enable_conflict_detector=True,
        ),
    )

    result = graph.invoke(make_initial_state("conflict.pdf", contract_id=13))
    assert result["overall_result"] == "NEEDS_REVIEW"
    assert any(
        item.error_type == "INTERNAL_CONFLICT" and item.field_name == "contract_value"
        for item in result["audit_items"]
    )


def test_extractors_and_ownership_validation_with_mock_client():
    party_json = (
        '{"party_a_name":{"value":"A","quote":"A"},'
        '"party_b_name":{"value":"B","quote":"B"},'
        '"party_b_tax_code":{"value":"0310000001","quote":"0310000001"},'
        '"party_b_legal_representative":{"value":null,"quote":null}}'
    )
    terms_json = (
        '{"contract_value":{"value":"500 triệu","quote":"500 triệu"},'
        '"effective_date":{"value":"01/03/2026","quote":"01/03/2026"},'
        '"payment_terms":{"value":null,"quote":null}}'
    )
    responses = iter([party_json, terms_json])

    class _FakeCompletions:
        def create(self, **_kwargs):
            return SimpleNamespace(
                choices=[SimpleNamespace(message=SimpleNamespace(content=next(responses)))]
            )

    fake_client = SimpleNamespace(chat=SimpleNamespace(completions=_FakeCompletions()))
    chunks = [{"chunk_id": 0, "page": 1, "text": "test"}]

    p_ext, _ = extract_party_fields(chunks, client=fake_client, model="m")
    t_ext, _ = extract_terms_fields(chunks, client=fake_client, model="m")
    merged = merge_agent_extractions(p_ext, t_ext)
    assert merged.party_b_tax_code.value == "0310000001"
    assert merged.contract_value.value == "500 triệu"

    # Kiểm tra bảo vệ ownership ở targeted retry: gửi nhầm field của nhóm khác phải raise ValueError.
    bad_field = [
        SimpleNamespace(
            name="contract_value",
            value="500 triệu",
            quote="bịa",
            status=FieldStatus.QUOTE_NOT_FOUND,
        )
    ]
    with pytest.raises(ValueError, match="không sở hữu"):
        extract_retry_fields(chunks, bad_field, client=fake_client, model="m", agent_role="party")
