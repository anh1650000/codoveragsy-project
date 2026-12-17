"""Các node xử lý và hàm nghiệp vụ thuần cho Contract Audit Agent (hỗ trợ cả V1 và V2 Multi-Agent)."""

from collections import Counter
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import datetime, timezone
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace

from app.agent.state import ContractAuditState
from app.core.config import get_setting
from app.db.seed_data import MASTER_ENTITIES
from app.extraction.extractor import (
    extract_fields,
    extract_party_fields,
    extract_retry_fields,
    extract_terms_fields,
    merge_agent_extractions,
)
from app.extraction.schema import (
    REQUIRED_FIELDS,
    AuditItem,
    ContractTermsExtraction,
    ExtractedField,
    FieldStatus,
    PartyExtraction,
    RawExtraction,
    VerifiedField,
)
from app.guardrails.citation_verifier import EXTRACTION_FIELD_NAMES, CitationVerifier
from app.guardrails.conflict_detector import CrossClauseConflictDetector
from app.llm.prompts import PARTY_FIELDS, TERMS_FIELDS
from app.parsing.document_parser import parse_document
from app.reconciliation.engine import MasterEntityLike, ReconciliationEngine
from app.retrieval.context_router import HybridContextRouter

# Hai trạng thái lỗi trích dẫn kích hoạt retry (và chuyển NEEDS_HUMAN_REVIEW nếu hết lượt).
FAILED_VERIFY_STATUSES: frozenset[FieldStatus] = frozenset(
    {FieldStatus.QUOTE_NOT_FOUND, FieldStatus.VALUE_NOT_IN_QUOTE}
)
DISCREPANCY_ERROR_TYPES: frozenset[str] = frozenset(
    {"ENTITY_NOT_FOUND", "IDENTITY_MISMATCH", "VALUE_OVER_LIMIT"}
)

ParserFn = Callable[[str | Path], list[dict]]
ExtractorFn = Callable[[Sequence[dict]], RawExtraction]
PartyExtractorFn = Callable[[Sequence[dict]], PartyExtraction]
TermsExtractorFn = Callable[[Sequence[dict]], ContractTermsExtraction]
RetryExtractorFn = Callable[[Sequence[dict], Sequence[VerifiedField]], dict[str, ExtractedField]]
TargetedRetryExtractorFn = Callable[
    [str, Sequence[dict], Sequence[VerifiedField]], dict[str, ExtractedField]
]
VerifierFn = Callable[[RawExtraction, Sequence[dict]], list[VerifiedField]]
ConflictDetectorFn = Callable[[Sequence[dict], Sequence[VerifiedField]], list[AuditItem]]
MasterEntitiesProviderFn = Callable[[], Sequence[MasterEntityLike]]


def _default_seed_master_entities() -> list[MasterEntityLike]:
    """Chuyển danh mục SEED_MASTER_ENTITIES sang các đối tượng hỗ trợ truy cập thuộc tính."""
    return [
        SimpleNamespace(
            vat_code=item["vat_code"],
            company_name=item["company_name"],
            legal_representative=item.get("legal_representative"),
            max_contract_value=Decimal(str(item["max_contract_value"]))
            if item.get("max_contract_value") is not None
            else None,
        )
        for item in MASTER_ENTITIES
    ]


def _parse_bool_setting(name: str, default: bool) -> bool:
    raw = get_setting(name)
    if raw is None:
        return default
    return raw.strip().lower() in {"1", "true", "yes", "on"}


def _parse_int_setting(name: str, default: int) -> int:
    raw = get_setting(name)
    if raw is None:
        return default
    try:
        value = int(raw)
    except ValueError as error:
        raise ValueError(f"Cấu hình {name} không hợp lệ: {raw!r}") from error
    if value < 0:
        raise ValueError(f"Cấu hình {name} không được âm: {value}")
    return value


@dataclass(frozen=True)
class AgentConfig:
    """Cấu hình hành vi của graph đọc từ .env để phục vụ chạy thật, ablation và đối chứng V1/V2."""

    enable_verifier: bool = True
    enable_retry: bool = True
    max_retries: int = 2
    enable_multi_agent: bool = False
    enable_context_router: bool = False
    enable_conflict_detector: bool = False

    @classmethod
    def from_env(cls) -> "AgentConfig":
        """Đọc các cờ cấu hình từ biến môi trường / file .env."""
        return cls(
            enable_verifier=_parse_bool_setting("ENABLE_VERIFIER", True),
            enable_retry=_parse_bool_setting("ENABLE_RETRY", True),
            max_retries=_parse_int_setting("MAX_RETRIES", 2),
            enable_multi_agent=_parse_bool_setting("ENABLE_MULTI_AGENT", False),
            enable_context_router=_parse_bool_setting("ENABLE_CONTEXT_ROUTER", False),
            enable_conflict_detector=_parse_bool_setting("ENABLE_CONFLICT_DETECTOR", False),
        )


def _make_trace_entry(node: str, summary: str, decision: str) -> dict[str, str]:
    """Tạo một bản ghi trace_log thống nhất theo mục 7 của AGENTS.md."""
    return {
        "node": node,
        "ts": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "summary": summary,
        "decision": decision,
    }


def _default_extractor(chunks: Sequence[dict]) -> RawExtraction:
    raw_extraction, _ = extract_fields(chunks)
    return raw_extraction


def _default_party_extractor(chunks: Sequence[dict]) -> PartyExtraction:
    party_extraction, _ = extract_party_fields(chunks)
    return party_extraction


def _default_terms_extractor(chunks: Sequence[dict]) -> ContractTermsExtraction:
    terms_extraction, _ = extract_terms_fields(chunks)
    return terms_extraction


def _default_retry_extractor(
    chunks: Sequence[dict],
    failed_fields: Sequence[VerifiedField],
) -> dict[str, ExtractedField]:
    retried, _ = extract_retry_fields(chunks, failed_fields)
    return retried


def _default_targeted_retry_extractor(
    agent_role: str,
    chunks: Sequence[dict],
    failed_fields: Sequence[VerifiedField],
) -> dict[str, ExtractedField]:
    retried, _ = extract_retry_fields(chunks, failed_fields, agent_role=agent_role)
    return retried


def _default_verifier(raw_extraction: RawExtraction, chunks: Sequence[dict]) -> list[VerifiedField]:
    return CitationVerifier().verify(raw_extraction, chunks)


def _default_conflict_detector(
    chunks: Sequence[dict],
    verified_fields: Sequence[VerifiedField],
) -> list[AuditItem]:
    return CrossClauseConflictDetector().detect(chunks, verified_fields)


def _bypass_verify(raw_extraction: RawExtraction) -> list[VerifiedField]:
    """Giả lập kết quả khi ENABLE_VERIFIER=false: mọi field có giá trị đều coi là VERIFIED."""
    results: list[VerifiedField] = []
    for field_name in EXTRACTION_FIELD_NAMES:
        extracted: ExtractedField = getattr(raw_extraction, field_name)
        status = FieldStatus.VERIFIED if extracted.value is not None else FieldStatus.NOT_PRESENT
        results.append(
            VerifiedField(
                name=field_name,
                value=extracted.value,
                quote=extracted.quote,
                status=status,
                match_score=None,
                page=None,
                chunk_id=None,
            )
        )
    return results


def _format_status_summary(verified_fields: Sequence[VerifiedField]) -> str:
    counts = Counter(vf.status for vf in verified_fields)
    ordered_statuses = (
        FieldStatus.VERIFIED,
        FieldStatus.QUOTE_NOT_FOUND,
        FieldStatus.VALUE_NOT_IN_QUOTE,
        FieldStatus.NOT_PRESENT,
    )
    parts = [f"{counts[st]} {st.value}" for st in ordered_statuses if counts[st] > 0]
    return ", ".join(parts) if parts else "0 field"


def collect_review_items(verified_fields: Sequence[VerifiedField]) -> list[AuditItem]:
    """Tạo AuditItem(NEEDS_HUMAN_REVIEW) cho các trường cần người kiểm tra thủ công."""
    items: list[AuditItem] = []
    for vf in verified_fields:
        if vf.status in FAILED_VERIFY_STATUSES:
            items.append(
                AuditItem(
                    error_type="NEEDS_HUMAN_REVIEW",
                    field_name=vf.name,
                    extracted_value=vf.value,
                    expected_value=None,
                    detail=f"Trường '{vf.name}' chưa đạt kiểm chứng trích dẫn ({vf.status.value}), cần người kiểm tra.",
                )
            )
        elif vf.status == FieldStatus.NOT_PRESENT and vf.name in REQUIRED_FIELDS:
            items.append(
                AuditItem(
                    error_type="NEEDS_HUMAN_REVIEW",
                    field_name=vf.name,
                    extracted_value=None,
                    expected_value=None,
                    detail=f"Trường bắt buộc '{vf.name}' không có trong tài liệu (NOT_PRESENT), cần người kiểm tra.",
                )
            )
    return items


def determine_overall_result(audit_items: Sequence[AuditItem]) -> str:
    """Xác định kết luận tổng thể theo thứ tự ưu tiên ở mục 7 của AGENTS.md."""
    if any(item.error_type in DISCREPANCY_ERROR_TYPES for item in audit_items):
        return "DISCREPANCY_FOUND"
    if any(item.error_type in {"NEEDS_HUMAN_REVIEW", "INTERNAL_CONFLICT"} for item in audit_items):
        return "NEEDS_REVIEW"
    return "CLEAN"


def build_nodes(
    *,
    parser: ParserFn | None = None,
    extractor: ExtractorFn | None = None,
    party_extractor: PartyExtractorFn | None = None,
    terms_extractor: TermsExtractorFn | None = None,
    retry_extractor: RetryExtractorFn | None = None,
    targeted_retry_extractor: TargetedRetryExtractorFn | None = None,
    verifier: VerifierFn | None = None,
    conflict_detector: ConflictDetectorFn | None = None,
    context_router: HybridContextRouter | None = None,
    reconciliation_engine: ReconciliationEngine | None = None,
    master_entities: Sequence[MasterEntityLike] | None = None,
    master_entities_provider: MasterEntitiesProviderFn | None = None,
    config: AgentConfig | None = None,
) -> dict[str, Callable[[ContractAuditState], dict]]:
    """Khởi tạo các node kèm dependency injection để test dễ thay bằng mock."""
    parse_fn = parser or parse_document
    extract_fn = extractor or _default_extractor
    party_extract_fn = party_extractor or _default_party_extractor
    terms_extract_fn = terms_extractor or _default_terms_extractor
    retry_extract_fn = retry_extractor or _default_retry_extractor
    targeted_retry_fn = targeted_retry_extractor or _default_targeted_retry_extractor
    verify_fn = verifier or _default_verifier
    conflict_fn = conflict_detector or _default_conflict_detector
    router = context_router or HybridContextRouter()
    engine = reconciliation_engine or ReconciliationEngine()
    cfg = config or AgentConfig.from_env()

    def parse_node(state: ContractAuditState) -> dict:
        chunks = parse_fn(state["file_path"])
        file_name = Path(state["file_path"]).name
        next_step = "route_context_node" if cfg.enable_multi_agent else "extract_node"
        return {
            "chunks": chunks,
            "trace_log": [
                _make_trace_entry(
                    node="parse_node",
                    summary=f"Đã tách {len(chunks)} chunks từ {file_name}",
                    decision=f"next: {next_step}",
                )
            ],
        }

    def route_context_node(state: ContractAuditState) -> dict:
        chunks = state["chunks"]
        if not cfg.enable_context_router:
            return {
                "party_chunks": chunks,
                "terms_chunks": chunks,
                "routing_metrics": {
                    "enabled": False,
                    "original_chunks": len(chunks),
                },
                "trace_log": [
                    _make_trace_entry(
                        node="route_context_node",
                        summary=f"Bỏ qua router: giữ nguyên {len(chunks)} chunks",
                        decision="skip: ENABLE_CONTEXT_ROUTER=false -> party_extraction_node",
                    )
                ],
            }

        party_ctx, terms_ctx = router.route_both(chunks)
        metrics = {
            "enabled": True,
            "original_chunks": len(chunks),
            "original_tokens": party_ctx.original_tokens,
            "party_chunks_count": len(party_ctx.chunks),
            "party_routed_tokens": party_ctx.routed_tokens,
            "party_reduction_pct": party_ctx.reduction_pct,
            "terms_chunks_count": len(terms_ctx.chunks),
            "terms_routed_tokens": terms_ctx.routed_tokens,
            "terms_reduction_pct": terms_ctx.reduction_pct,
        }
        return {
            "party_chunks": party_ctx.chunks,
            "terms_chunks": terms_ctx.chunks,
            "routing_metrics": metrics,
            "trace_log": [
                _make_trace_entry(
                    node="route_context_node",
                    summary=(
                        f"Định tuyến BM25: party {len(party_ctx.chunks)}/{len(chunks)} chunks "
                        f"(giảm {party_ctx.reduction_pct}%), terms {len(terms_ctx.chunks)}/{len(chunks)} chunks "
                        f"(giảm {terms_ctx.reduction_pct}%)"
                    ),
                    decision="next: party_extraction_node",
                )
            ],
        }

    def extract_node(state: ContractAuditState) -> dict:
        chunks = state["chunks"]
        target_chunks = (
            router.route_combined(chunks).chunks if cfg.enable_context_router else chunks
        )
        raw_extraction = extract_fn(target_chunks)
        present_count = sum(
            1
            for name in EXTRACTION_FIELD_NAMES
            if getattr(raw_extraction, name).value is not None
        )
        return {
            "raw_extraction": raw_extraction,
            "trace_log": [
                _make_trace_entry(
                    node="extract_node",
                    summary=f"Trích xuất {present_count}/{len(EXTRACTION_FIELD_NAMES)} field có giá trị",
                    decision="next: verify_citation_node",
                )
            ],
        }

    def party_extraction_node(state: ContractAuditState) -> dict:
        target_chunks = state.get("party_chunks") or state["chunks"]
        party_ext = party_extract_fn(target_chunks)
        present_count = sum(
            1 for name in PARTY_FIELDS if getattr(party_ext, name).value is not None
        )
        return {
            "party_extraction": party_ext,
            "trace_log": [
                _make_trace_entry(
                    node="party_extraction_node",
                    summary=f"Agent định danh trích {present_count}/{len(PARTY_FIELDS)} field trên {len(target_chunks)} chunks",
                    decision="next: contract_terms_extraction_node",
                )
            ],
        }

    def contract_terms_extraction_node(state: ContractAuditState) -> dict:
        target_chunks = state.get("terms_chunks") or state["chunks"]
        terms_ext = terms_extract_fn(target_chunks)
        present_count = sum(
            1 for name in TERMS_FIELDS if getattr(terms_ext, name).value is not None
        )
        return {
            "terms_extraction": terms_ext,
            "trace_log": [
                _make_trace_entry(
                    node="contract_terms_extraction_node",
                    summary=f"Agent điều khoản trích {present_count}/{len(TERMS_FIELDS)} field trên {len(target_chunks)} chunks",
                    decision="next: merge_extractions_node",
                )
            ],
        }

    def merge_extractions_node(state: ContractAuditState) -> dict:
        party_ext = state.get("party_extraction")
        terms_ext = state.get("terms_extraction")
        if party_ext is None or terms_ext is None:
            raise RuntimeError("Thiếu kết quả từ một trong hai agent trước khi chạy merge_extractions_node.")
        merged = merge_agent_extractions(party_ext, terms_ext)
        present_count = sum(
            1
            for name in EXTRACTION_FIELD_NAMES
            if getattr(merged, name).value is not None
        )
        return {
            "raw_extraction": merged,
            "trace_log": [
                _make_trace_entry(
                    node="merge_extractions_node",
                    summary=f"Ghép thuần code 4 party + 3 terms -> {present_count}/7 field có giá trị",
                    decision="next: verify_citation_node",
                )
            ],
        }

    def verify_citation_node(state: ContractAuditState) -> dict:
        raw_extraction = state.get("raw_extraction")
        if raw_extraction is None:
            raise RuntimeError("Thiếu raw_extraction trước khi chạy verify_citation_node.")

        next_on_finish = "detect_conflicts_node" if cfg.enable_multi_agent else "reconcile_db_node"

        if not cfg.enable_verifier:
            verified_fields = _bypass_verify(raw_extraction)
            return {
                "verified_fields": verified_fields,
                "trace_log": [
                    _make_trace_entry(
                        node="verify_citation_node",
                        summary=f"Bỏ qua verifier: {_format_status_summary(verified_fields)}",
                        decision=f"skip: ENABLE_VERIFIER=false -> {next_on_finish}",
                    )
                ],
            }

        verified_fields = verify_fn(raw_extraction, state["chunks"])
        failed_count = sum(1 for vf in verified_fields if vf.status in FAILED_VERIFY_STATUSES)
        retry_count = state.get("retry_count", 0)

        if failed_count == 0:
            decision = f"tất cả hợp lệ -> {next_on_finish}"
        elif not cfg.enable_retry:
            decision = f"skip retry (ENABLE_RETRY=false): {failed_count} field lỗi -> {next_on_finish}"
        elif retry_count < cfg.max_retries:
            decision = f"retry: {failed_count} field lỗi"
        else:
            decision = f"hết lượt retry ({retry_count}/{cfg.max_retries}): {failed_count} field lỗi -> {next_on_finish}"

        return {
            "verified_fields": verified_fields,
            "trace_log": [
                _make_trace_entry(
                    node="verify_citation_node",
                    summary=_format_status_summary(verified_fields),
                    decision=decision,
                )
            ],
        }

    def retry_extraction_node(state: ContractAuditState) -> dict:
        raw_extraction = state.get("raw_extraction")
        if raw_extraction is None:
            raise RuntimeError("Thiếu raw_extraction trước khi chạy retry_extraction_node.")

        failed_fields = [
            vf for vf in state["verified_fields"] if vf.status in FAILED_VERIFY_STATUSES
        ]
        failed_names = {vf.name for vf in failed_fields}
        source_chunks = (
            router.route_combined(state["chunks"]).chunks
            if cfg.enable_context_router
            else state["chunks"]
        )
        retried_fields = retry_extract_fn(source_chunks, failed_fields)

        safe_updates = {
            name: field
            for name, field in retried_fields.items()
            if name in failed_names
        }
        merged_raw = raw_extraction.model_copy(update=safe_updates)
        new_retry_count = state.get("retry_count", 0) + 1

        return {
            "raw_extraction": merged_raw,
            "retry_count": new_retry_count,
            "trace_log": [
                _make_trace_entry(
                    node="retry_extraction_node",
                    summary=f"Yêu cầu lại {len(failed_fields)} field: {', '.join(vf.name for vf in failed_fields)}",
                    decision=f"retry_count={new_retry_count} -> verify_citation_node",
                )
            ],
        }

    def targeted_retry_node(state: ContractAuditState) -> dict:
        """Chỉ gọi lại đúng agent sở hữu các field lỗi (tuần tự nếu cả hai nhóm đều lỗi)."""
        raw_extraction = state.get("raw_extraction")
        if raw_extraction is None:
            raise RuntimeError("Thiếu raw_extraction trước khi chạy targeted_retry_node.")

        failed_fields = [
            vf for vf in state["verified_fields"] if vf.status in FAILED_VERIFY_STATUSES
        ]
        party_failed = [vf for vf in failed_fields if vf.name in PARTY_FIELDS]
        terms_failed = [vf for vf in failed_fields if vf.name in TERMS_FIELDS]

        safe_updates: dict[str, ExtractedField] = {}
        called_agents: list[str] = []

        if party_failed:
            party_allowed = {vf.name for vf in party_failed}
            party_chunks = state.get("party_chunks") or state["chunks"]
            party_updates = targeted_retry_fn("party", party_chunks, party_failed)
            for name, field in party_updates.items():
                if name in party_allowed:
                    safe_updates[name] = field
            called_agents.append(
                f"party_extraction_agent({', '.join(vf.name for vf in party_failed)})"
            )

        if terms_failed:
            terms_allowed = {vf.name for vf in terms_failed}
            terms_chunks = state.get("terms_chunks") or state["chunks"]
            terms_updates = targeted_retry_fn("terms", terms_chunks, terms_failed)
            for name, field in terms_updates.items():
                if name in terms_allowed:
                    safe_updates[name] = field
            called_agents.append(
                f"contract_terms_extraction_agent({', '.join(vf.name for vf in terms_failed)})"
            )

        merged_raw = raw_extraction.model_copy(update=safe_updates)
        new_retry_count = state.get("retry_count", 0) + 1

        return {
            "raw_extraction": merged_raw,
            "retry_count": new_retry_count,
            "trace_log": [
                _make_trace_entry(
                    node="targeted_retry_node",
                    summary=f"Targeted retry: {'; '.join(called_agents) if called_agents else 'không có field lỗi'}",
                    decision=f"retry_count={new_retry_count} -> verify_citation_node",
                )
            ],
        }

    def detect_conflicts_node(state: ContractAuditState) -> dict:
        if not cfg.enable_conflict_detector:
            return {
                "conflict_items": [],
                "trace_log": [
                    _make_trace_entry(
                        node="detect_conflicts_node",
                        summary="Bỏ qua kiểm tra mâu thuẫn nội tại",
                        decision="skip: ENABLE_CONFLICT_DETECTOR=false -> reconcile_db_node",
                    )
                ],
            }

        conflicts = conflict_fn(state["chunks"], state.get("verified_fields", []))
        return {
            "conflict_items": conflicts,
            "trace_log": [
                _make_trace_entry(
                    node="detect_conflicts_node",
                    summary=f"Phát hiện {len(conflicts)} mâu thuẫn nội tại trong hợp đồng",
                    decision="next: reconcile_db_node",
                )
            ],
        }

    def reconcile_db_node(state: ContractAuditState) -> dict:
        # 1. Gom các trường cần người duyệt (không đạt kiểm chứng trích dẫn hoặc thiếu trường bắt buộc)
        review_items = collect_review_items(state["verified_fields"])

        # 2. Lấy danh sách master_entities để đối soát
        if master_entities_provider is not None:
            entities = master_entities_provider()
        elif master_entities is not None:
            entities = master_entities
        else:
            entities = _default_seed_master_entities()

        # 3. Chạy engine đối soát thuần trên các trường VERIFIED
        reconciled_items = engine.reconcile(
            verified_fields=state["verified_fields"],
            master_entities=entities,
            existing_review_items=review_items,
        )

        # 4. Gom thêm mâu thuẫn nội tại (từ detect_conflicts_node hoặc chạy trực tiếp ở single-agent V2)
        conflict_items = list(state.get("conflict_items", []))
        if not cfg.enable_multi_agent and cfg.enable_conflict_detector and not conflict_items:
            conflict_items = conflict_fn(state["chunks"], state["verified_fields"])

        # 5. Ghép kết quả không trùng lặp
        existing_signatures = {
            (item.error_type, item.field_name) for item in review_items
        }
        all_audit_items = list(review_items)
        for item in [*reconciled_items, *conflict_items]:
            sig = (item.error_type, item.field_name)
            if sig not in existing_signatures:
                all_audit_items.append(item)
                existing_signatures.add(sig)

        discrepancy_count = sum(1 for item in all_audit_items if item.error_type in DISCREPANCY_ERROR_TYPES)
        review_count = sum(
            1 for item in all_audit_items if item.error_type in {"NEEDS_HUMAN_REVIEW", "INTERNAL_CONFLICT"}
        )

        summary = (
            f"Đối soát với {len(entities)} đối tác: "
            f"{discrepancy_count} sai lệch, {review_count} cần review/mâu thuẫn"
            if cfg.enable_conflict_detector
            else f"Đối soát với {len(entities)} đối tác: {discrepancy_count} sai lệch, {review_count} cần review"
        )
        decision = (
            "phát hiện sai lệch -> generate_report_node"
            if discrepancy_count > 0
            else ("cần kiểm tra thủ công -> generate_report_node" if review_count > 0 else "hợp lệ -> generate_report_node")
        )

        return {
            "audit_items": all_audit_items,
            "trace_log": [
                _make_trace_entry(
                    node="reconcile_db_node",
                    summary=summary,
                    decision=decision,
                )
            ],
        }

    def generate_report_node(state: ContractAuditState) -> dict:
        audit_items = state.get("audit_items", [])
        overall_result = determine_overall_result(audit_items)
        report = {
            "contract_id": state["contract_id"],
            "file_path": state["file_path"],
            "overall_result": overall_result,
            "fields": [vf.model_dump(mode="json") for vf in state.get("verified_fields", [])],
            "audit_items": [item.model_dump(mode="json") for item in audit_items],
            "retry_count": state.get("retry_count", 0),
            "routing_metrics": state.get("routing_metrics"),
        }
        return {
            "overall_result": overall_result,
            "report": report,
            "trace_log": [
                _make_trace_entry(
                    node="generate_report_node",
                    summary=f"overall_result={overall_result}, {len(audit_items)} cảnh báo",
                    decision="END",
                )
            ],
        }

    return {
        "parse_node": parse_node,
        "route_context_node": route_context_node,
        "extract_node": extract_node,
        "party_extraction_node": party_extraction_node,
        "contract_terms_extraction_node": contract_terms_extraction_node,
        "merge_extractions_node": merge_extractions_node,
        "verify_citation_node": verify_citation_node,
        "retry_extraction_node": retry_extraction_node,
        "targeted_retry_node": targeted_retry_node,
        "detect_conflicts_node": detect_conflicts_node,
        "reconcile_db_node": reconcile_db_node,
        "generate_report_node": generate_report_node,
    }
