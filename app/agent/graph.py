"""Lắp ráp LangGraph StateGraph cho quy trình thẩm định hợp đồng (V1 single-agent & V2 multi-agent)."""

from collections.abc import Sequence
from pathlib import Path
from typing import Literal

from langgraph.graph import END, START, StateGraph

from app.agent.nodes import (
    FAILED_VERIFY_STATUSES,
    AgentConfig,
    ConflictDetectorFn,
    ExtractorFn,
    MasterEntitiesProviderFn,
    ParserFn,
    PartyExtractorFn,
    RetryExtractorFn,
    TargetedRetryExtractorFn,
    TermsExtractorFn,
    VerifierFn,
    build_nodes,
)
from app.agent.state import ContractAuditState
from app.reconciliation.engine import MasterEntityLike, ReconciliationEngine
from app.retrieval.context_router import HybridContextRouter


def make_initial_state(file_path: str | Path, contract_id: int = 0) -> ContractAuditState:
    """Tạo state khởi đầu chuẩn cho một lần chạy graph."""
    return {
        "contract_id": contract_id,
        "file_path": str(file_path),
        "chunks": [],
        "party_chunks": [],
        "terms_chunks": [],
        "routing_metrics": None,
        "party_extraction": None,
        "terms_extraction": None,
        "raw_extraction": None,
        "verified_fields": [],
        "retry_count": 0,
        "conflict_items": [],
        "audit_items": [],
        "overall_result": None,
        "report": None,
        "trace_log": [],
    }


def build_contract_audit_graph(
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
):
    """Dựng và compile StateGraph theo cấu hình V1 hoặc V2 Multi-Agent tuần tự."""
    cfg = config or AgentConfig.from_env()
    nodes = build_nodes(
        parser=parser,
        extractor=extractor,
        party_extractor=party_extractor,
        terms_extractor=terms_extractor,
        retry_extractor=retry_extractor,
        targeted_retry_extractor=targeted_retry_extractor,
        verifier=verifier,
        conflict_detector=conflict_detector,
        context_router=context_router,
        reconciliation_engine=reconciliation_engine,
        master_entities=master_entities,
        master_entities_provider=master_entities_provider,
        config=cfg,
    )

    def route_after_verify(state: ContractAuditState) -> Literal["retry", "reconcile"]:
        """Quyết định thử lại field lỗi hay đi tiếp sang phát hiện mâu thuẫn / đối soát."""
        if not cfg.enable_verifier or not cfg.enable_retry:
            return "reconcile"
        if state.get("retry_count", 0) >= cfg.max_retries:
            return "reconcile"
        has_failed = any(
            vf.status in FAILED_VERIFY_STATUSES
            for vf in state.get("verified_fields", [])
        )
        return "retry" if has_failed else "reconcile"

    builder = StateGraph(ContractAuditState)

    if cfg.enable_multi_agent:
        active_node_names = (
            "parse_node",
            "route_context_node",
            "party_extraction_node",
            "contract_terms_extraction_node",
            "merge_extractions_node",
            "verify_citation_node",
            "targeted_retry_node",
            "detect_conflicts_node",
            "reconcile_db_node",
            "generate_report_node",
        )
        for node_name in active_node_names:
            builder.add_node(node_name, nodes[node_name])

        builder.add_edge(START, "parse_node")
        builder.add_edge("parse_node", "route_context_node")
        builder.add_edge("route_context_node", "party_extraction_node")
        builder.add_edge("party_extraction_node", "contract_terms_extraction_node")
        builder.add_edge("contract_terms_extraction_node", "merge_extractions_node")
        builder.add_edge("merge_extractions_node", "verify_citation_node")
        builder.add_conditional_edges(
            "verify_citation_node",
            route_after_verify,
            {
                "retry": "targeted_retry_node",
                "reconcile": "detect_conflicts_node",
            },
        )
        builder.add_edge("targeted_retry_node", "verify_citation_node")
        builder.add_edge("detect_conflicts_node", "reconcile_db_node")
        builder.add_edge("reconcile_db_node", "generate_report_node")
        builder.add_edge("generate_report_node", END)
    else:
        active_node_names = (
            "parse_node",
            "extract_node",
            "verify_citation_node",
            "retry_extraction_node",
            "reconcile_db_node",
            "generate_report_node",
        )
        for node_name in active_node_names:
            builder.add_node(node_name, nodes[node_name])

        builder.add_edge(START, "parse_node")
        builder.add_edge("parse_node", "extract_node")
        builder.add_edge("extract_node", "verify_citation_node")
        builder.add_conditional_edges(
            "verify_citation_node",
            route_after_verify,
            {
                "retry": "retry_extraction_node",
                "reconcile": "reconcile_db_node",
            },
        )
        builder.add_edge("retry_extraction_node", "verify_citation_node")
        builder.add_edge("reconcile_db_node", "generate_report_node")
        builder.add_edge("generate_report_node", END)

    return builder.compile()
