"""Định tuyến ngữ cảnh lai BM25 + từ khóa nghiệp vụ + cửa sổ lân cận cho num_ctx=4096."""

from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import dataclass

from rapidfuzz import fuzz
from rank_bm25 import BM25Okapi

from app.core.config import get_setting
from app.guardrails.normalizers import normalize_text

_LEXICAL_TOKEN_RE = re.compile(r"[^\W_]+", re.UNICODE)
_HAS_DIGIT_RE = re.compile(r"\d")

DEFAULT_ROUTER_MAX_TOKENS = 1800
DEFAULT_TOP_K = 16
DEFAULT_NEIGHBOR_WINDOW = 1

_PARTY_QUERY_TOKENS: tuple[str, ...] = (
    "bên", "a", "bên", "b", "công", "ty", "đơn", "vị", "chủ", "đầu", "tư",
    "nhà", "thầu", "đối", "tác", "mã", "số", "thuế", "mst", "cccd",
    "căn", "cước", "dân", "cmnd", "chứng", "minh", "thuê", "bán", "mua",
    "chúng", "tôi", "gồm",
    "đại", "diện", "pháp", "luật", "giám", "đốc", "ông", "bà", "chức", "vụ",
)
_PARTY_PHRASE_BOOSTS: tuple[tuple[str, float], ...] = (
    ("sau đây gọi là bên a", 5.5),
    ("sau đây gọi là bên b", 5.5),
    ("bên a", 3.5),
    ("bên b", 4.5),
    ("mã số thuế", 5.0),
    ("mst", 4.0),
    ("căn cước công dân", 4.5),
    ("căn cước", 4.5),
    ("chứng minh nhân dân", 4.0),
    ("cmnd", 4.0),
    ("người đại diện", 4.5),
    ("đại diện theo pháp luật", 4.5),
    ("đại diện pháp luật", 4.5),
    ("cccd", 3.5),
    ("bên cho thuê", 4.0),
    ("bên thuê", 4.0),
    ("bên bán", 3.5),
    ("bên mua", 3.5),
    ("chúng tôi gồm", 3.5),
    ("đối tác", 2.5),
    ("nhà thầu", 2.0),
    ("chủ đầu tư", 2.0),
)
_PARTY_HEADER_ANCHORS: tuple[str, ...] = (
    "sau đây gọi là bên a",
    "sau đây gọi là bên b",
    "bên a:",
    "bên b:",
    "bên cho thuê",
    "bên thuê",
    "chúng tôi gồm",
)

_TERMS_QUERY_TOKENS: tuple[str, ...] = (
    "giá", "trị", "hợp", "đồng", "tổng", "số", "tiền", "đồng", "vnđ", "vnd",
    "usd", "triệu", "tỷ", "ngày", "hiệu", "lực", "ký", "kết", "hôm", "nay",
    "tháng", "năm", "thanh", "toán", "tạm", "ứng", "nghiệm", "thu", "đợt",
    "phụ", "lục", "thời", "hạn", "hóa", "đơn",
)
_TERMS_PHRASE_BOOSTS: tuple[tuple[str, float], ...] = (
    ("giá trị hợp đồng", 5.0),
    ("tổng giá trị", 5.0),
    ("giá trị thanh toán", 4.0),
    ("giá trị chính thức", 4.0),
    ("ngày hiệu lực", 4.5),
    ("có hiệu lực", 4.5),
    ("ngày ký kết", 4.0),
    ("hôm nay, ngày", 4.0),
    ("hôm nay ngày", 4.0),
    ("thời hạn thanh toán", 4.5),
    ("điều khoản thanh toán", 4.5),
    ("thanh toán", 3.5),
    ("tạm ứng", 2.5),
    ("nghiệm thu", 2.5),
    ("triệu", 2.0),
    ("tỷ", 2.5),
    ("vnđ", 2.0),
    ("vnd", 2.0),
    ("usd", 2.0),
)


def _tokenize_for_bm25(text: str) -> list[str]:
    return _LEXICAL_TOKEN_RE.findall(normalize_text(text))


def estimate_tokens(text: str) -> int:
    """Ước lượng số token bảo thủ cho tiếng Việt/bảng biểu để không vượt ngưỡng num_ctx=4096."""
    if not text:
        return 0
    lexical_count = len(_LEXICAL_TOKEN_RE.findall(text))
    # Hệ số 1.8 token/từ + sàn len(text)//2 giúp tránh đánh giá thấp dấu câu, số và chữ có dấu tiếng Việt.
    return max(int(lexical_count * 1.8) + 2, (len(text) // 2) + 2)


def _load_default_max_tokens() -> int:
    raw = get_setting("ROUTER_MAX_TOKENS")
    if raw is None or not raw.strip():
        return DEFAULT_ROUTER_MAX_TOKENS
    try:
        value = int(raw)
    except ValueError as error:
        raise ValueError(f"ROUTER_MAX_TOKENS không hợp lệ: {raw!r}") from error
    if value <= 0:
        raise ValueError(f"ROUTER_MAX_TOKENS phải > 0: {value}")
    return value


@dataclass(frozen=True)
class RoutedContext:
    """Kết quả định tuyến ngữ cảnh cho một nhóm trường hoặc toàn hợp đồng."""

    group: str
    chunks: list[dict]
    selected_chunk_ids: list[int]
    original_tokens: int
    routed_tokens: int
    reduction_pct: float


class HybridContextRouter:
    """Định tuyến ngữ cảnh bằng BM25Okapi kết hợp từ khóa neo và mở rộng cửa sổ lân cận."""

    def __init__(
        self,
        max_tokens: int | None = None,
        top_k: int = DEFAULT_TOP_K,
        neighbor_window: int = DEFAULT_NEIGHBOR_WINDOW,
    ) -> None:
        self.max_tokens = max_tokens if max_tokens is not None else _load_default_max_tokens()
        self.top_k = max(1, int(top_k))
        self.neighbor_window = max(0, int(neighbor_window))

    def route_for_group(
        self,
        chunks: Sequence[dict],
        group: str,
        max_tokens: int | None = None,
    ) -> RoutedContext:
        """Chọn các chunk liên quan nhất cho nhóm 'party' hoặc 'terms' trong ngân sách token."""
        if group not in {"party", "terms"}:
            raise ValueError(f"Nhóm router không hợp lệ: {group!r}")
        budget = max_tokens if max_tokens is not None else self.max_tokens
        if not chunks:
            return RoutedContext(
                group=group,
                chunks=[],
                selected_chunk_ids=[],
                original_tokens=0,
                routed_tokens=0,
                reduction_pct=0.0,
            )

        chunk_tokens = [estimate_tokens(str(ch.get("text") or "")) for ch in chunks]
        original_tokens = sum(chunk_tokens)

        tokenized_corpus = [_tokenize_for_bm25(str(ch.get("text") or "")) for ch in chunks]
        non_empty_corpus = [toks if toks else ["_empty_"] for toks in tokenized_corpus]
        bm25 = BM25Okapi(non_empty_corpus)

        query_tokens = list(_PARTY_QUERY_TOKENS if group == "party" else _TERMS_QUERY_TOKENS)
        phrase_boosts = _PARTY_PHRASE_BOOSTS if group == "party" else _TERMS_PHRASE_BOOSTS

        raw_bm25 = bm25.get_scores(query_tokens)
        max_bm25 = max(float(s) for s in raw_bm25) if len(raw_bm25) > 0 else 0.0

        scored: list[tuple[float, int]] = []
        n_chunks = len(chunks)
        early_window = min(18, max(6, int(0.15 * n_chunks)))

        for idx, chunk in enumerate(chunks):
            norm_text = normalize_text(str(chunk.get("text") or ""))
            bm25_norm = (float(raw_bm25[idx]) / max_bm25) * 3.0 if max_bm25 > 0.0 else 0.0
            kw_score = sum(weight for phrase, weight in phrase_boosts if phrase in norm_text)

            extra_score = 0.0
            if group == "party" and idx < early_window:
                # Phần định danh Bên A/Bên B thường nằm ở đầu hợp đồng; cộng điểm vị trí nhẹ để giữ nhãn.
                extra_score += 1.5 * (1.0 - idx / max(1, early_window))
            elif group == "terms":
                if chunk.get("block_type") == "table_row" and _HAS_DIGIT_RE.search(norm_text):
                    extra_score += 1.5

            total_score = bm25_norm + kw_score + extra_score
            scored.append((total_score, idx))

        # Sắp xếp giảm dần theo điểm; ưu tiên chunk đầu nếu bằng điểm.
        scored.sort(key=lambda item: (-item[0], item[1]))
        seed_indices = [idx for _score, idx in scored[: self.top_k]]

        selected_idx_set: set[int] = set()
        used_tokens = 0

        def _try_add(candidate_idx: int) -> bool:
            nonlocal used_tokens
            if candidate_idx < 0 or candidate_idx >= n_chunks or candidate_idx in selected_idx_set:
                return False
            cost = chunk_tokens[candidate_idx]
            # Bảo đảm ít nhất luôn giữ được 1 chunk đầu tiên ngay cả khi chunk đơn lẻ hơi dài.
            if used_tokens + cost > budget and selected_idx_set:
                return False
            selected_idx_set.add(candidate_idx)
            used_tokens += cost
            return True

        # Luôn ưu tiên giữ chunk tiêu đề đầu tiên nếu ngắn để LLM nắm ngữ cảnh mở đầu văn bản.
        if chunk_tokens[0] <= 120:
            _try_add(0)

        # Thêm từng seed kèm cửa sổ lân cận ±neighbor_window để tránh đứt mạch nhãn (vd "BÊN B:" và dòng sau).
        for seed in seed_indices:
            _try_add(seed)
            for offset in range(1, self.neighbor_window + 1):
                _try_add(seed - offset)
                _try_add(seed + offset)
            # Khi chunk neo là tiêu đề giới thiệu Bên A/Bên B (thường tách nhiều dòng: tên, sinh năm, CCCD/MST, địa chỉ),
            # mở rộng thêm về phía dưới để không cắt mất thông tin định danh ở các dòng tiếp theo.
            if group == "party":
                seed_norm = normalize_text(str(chunks[seed].get("text") or ""))
                if any(anchor in seed_norm for anchor in _PARTY_HEADER_ANCHORS):
                    forward_window = max(self.neighbor_window, 4)
                    for offset in range(self.neighbor_window + 1, forward_window + 1):
                        _try_add(seed + offset)

        ordered_indices = sorted(selected_idx_set)
        selected_chunks = [dict(chunks[i]) for i in ordered_indices]
        selected_ids = [int(chunks[i]["chunk_id"]) for i in ordered_indices]
        routed_tokens = sum(chunk_tokens[i] for i in ordered_indices)
        reduction_pct = (
            max(0.0, (1.0 - (routed_tokens / original_tokens)) * 100.0)
            if original_tokens > 0
            else 0.0
        )

        return RoutedContext(
            group=group,
            chunks=selected_chunks,
            selected_chunk_ids=selected_ids,
            original_tokens=original_tokens,
            routed_tokens=routed_tokens,
            reduction_pct=round(reduction_pct, 2),
        )

    def route_both(
        self,
        chunks: Sequence[dict],
        max_tokens: int | None = None,
    ) -> tuple[RoutedContext, RoutedContext]:
        """Định tuyến tách biệt hai nhóm ngữ cảnh cho party_extraction_agent và contract_terms_extraction_agent."""
        return (
            self.route_for_group(chunks, "party", max_tokens=max_tokens),
            self.route_for_group(chunks, "terms", max_tokens=max_tokens),
        )

    def route_combined(
        self,
        chunks: Sequence[dict],
        max_tokens: int | None = None,
    ) -> RoutedContext:
        """Hợp nhất ngữ cảnh định tuyến cho chế độ single-agent khi bật ENABLE_CONTEXT_ROUTER."""
        budget = max_tokens if max_tokens is not None else self.max_tokens
        if not chunks:
            return RoutedContext("combined", [], [], 0, 0, 0.0)

        half_budget = max(400, budget // 2)
        party_res = self.route_for_group(chunks, "party", max_tokens=half_budget)
        terms_res = self.route_for_group(chunks, "terms", max_tokens=half_budget)

        party_set = set(party_res.selected_chunk_ids)
        terms_set = set(terms_res.selected_chunk_ids)
        union_ids = party_set | terms_set

        ordered_chunks: list[dict] = []
        selected_ids: list[int] = []
        used_tokens = 0
        original_tokens = sum(estimate_tokens(str(ch.get("text") or "")) for ch in chunks)

        for chunk in chunks:
            cid = int(chunk["chunk_id"])
            if cid not in union_ids:
                continue
            cost = estimate_tokens(str(chunk.get("text") or ""))
            if used_tokens + cost > budget and ordered_chunks:
                continue
            ordered_chunks.append(dict(chunk))
            selected_ids.append(cid)
            used_tokens += cost

        reduction_pct = (
            max(0.0, (1.0 - (used_tokens / original_tokens)) * 100.0)
            if original_tokens > 0
            else 0.0
        )
        return RoutedContext(
            group="combined",
            chunks=ordered_chunks,
            selected_chunk_ids=selected_ids,
            original_tokens=original_tokens,
            routed_tokens=used_tokens,
            reduction_pct=round(reduction_pct, 2),
        )


def compute_retrieval_recall(
    all_chunks: Sequence[dict],
    routed_party_ids: Sequence[int],
    routed_terms_ids: Sequence[int],
    gold_quotes: dict[str, str | None],
    threshold: float = 85.0,
) -> tuple[int, int, dict[str, bool]]:
    """Đo Retrieval Recall@K: tỷ lệ trường có gold_quote tìm được nằm trong ngữ cảnh đã định tuyến."""
    party_fields = {
        "party_a_name",
        "party_b_name",
        "party_b_tax_code",
        "party_b_legal_representative",
    }
    party_chunks = [ch for ch in all_chunks if int(ch["chunk_id"]) in set(routed_party_ids)]
    terms_chunks = [ch for ch in all_chunks if int(ch["chunk_id"]) in set(routed_terms_ids)]

    hits = 0
    total = 0
    per_field: dict[str, bool] = {}

    for field_name, quote in gold_quotes.items():
        if not quote:
            continue
        total += 1
        norm_q = normalize_text(quote)
        target_chunks = party_chunks if field_name in party_fields else terms_chunks
        joined = normalize_text(" ".join(str(ch.get("text") or "") for ch in target_chunks))
        if not joined:
            per_field[field_name] = False
            continue
        score = fuzz.ratio(norm_q, joined) if len(norm_q) > len(joined) else fuzz.partial_ratio(norm_q, joined)
        ok = score >= threshold
        per_field[field_name] = ok
        if ok:
            hits += 1

    return hits, total, per_field
