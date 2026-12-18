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
# Phát hiện dòng khai báo định danh thực sự (ví dụ "Bên A: ...", "Bên mua bảo hiểm:", "Đại diện ông(bà) : ...")
# thay vì các câu điều khoản nghĩa vụ dài chỉ nhắc lại "Bên A ... Bên B ...".
_PARTY_DECL_LINE_RE = re.compile(
    r"^(?:[ivx\d]+\s*[.\)]\s*|[-•*+]\s*)?"
    r"(?:bên\s*[ab]\b|bên\s+(?:cho\s+thuê|thuê|bán|mua|giao|nhận|ủy\s+quyền|uỷ\s+quyền|"
    r"được\s+ủy\s+quyền|được\s+uỷ\s+quyền|cung\s+cấp|sử\s+dụng|vận\s+chuyển|thuê\s+vận\s+chuyển|"
    r"mua\s+bảo\s+hiểm|bảo\s+hiểm|cho\s+vay|vay)|"
    r"doanh\s+nghiệp\s+bảo\s+hiểm|nhà\s+thầu|chủ\s+đầu\s+tư|thông\s+tin\s+bên\s+mua\s+bảo\s+hiểm)"
    r"\s*(?:\([^)]*\))?\s*[:\-–]?",
    re.UNICODE,
)
_PARTY_KV_TAX_RE = re.compile(
    r"(?:mã\s+số\s+thuế|mst|cccd|cmnd|căn\s+cước(?:\s+công\s+dân)?|chứng\s+minh\s+nhân\s+dân|đkdn|đkkd)"
    r"[^0-9]{0,20}\d{8,13}",
    re.UNICODE,
)
_PARTY_KV_REP_RE = re.compile(
    r"(?:người\s+đại\s+diện|đại\s+diện(?:\s+(?:ông|bà|ông\s*\(bà\)|theo\s+pháp\s+luật|pháp\s+luật))?|"
    r"chức\s+vụ|tổng\s+giám\s+đốc|giám\s+đốc)\s*[:\-–]",
    re.UNICODE,
)
# Phát hiện các tín hiệu số liệu cụ thể cho nhóm điều khoản (tiền tệ, ngày tháng, kỳ hạn thanh toán)
_MONEY_SIGNAL_RE = re.compile(
    r"(?:\d[\d.,]{2,}\s*(?:đồng|vnđ|vnd|usd|triệu|tỷ|tỉ)|"
    r"(?:giá\s+trị|tổng\s+(?:giá\s+trị|phí|số\s+tiền|cộng)|số\s+tiền|phí\s+bảo\s+hiểm|"
    r"giá\s+thuê|tiền\s+thuê|tiền\s+công|cước\s+vận\s+chuyển|hạn\s+mức)[^0-9]{0,35}\d[\d.,]{2,})",
    re.UNICODE,
)
_DATE_SIGNAL_RE = re.compile(
    r"(?:\b\d{1,2}\s*[/-]\s*\d{1,2}\s*[/-]\s*\d{4}\b|ngày\s+\d{1,2}\s+tháng\s+\d{1,2}\s+năm\s+\d{4})",
    re.UNICODE,
)
_PAYMENT_SIGNAL_RE = re.compile(
    r"(?:thanh\s+toán|định\s+kỳ\s+đóng\s+phí|phương\s+thức\s+(?:thanh\s+toán|đóng\s+phí)|"
    r"chuyển\s+khoản|tiền\s+mặt|tạm\s+ứng|trong\s+vòng\s+\d+\s+ngày|"
    r"hàng\s+tháng|hàng\s+quý|hàng\s+năm|đóng\s+phí\s+một\s+lần)",
    re.UNICODE,
)

DEFAULT_ROUTER_MAX_TOKENS = 1800
DEFAULT_TOP_K = 16
DEFAULT_NEIGHBOR_WINDOW = 1
_MAX_SINGLE_CHUNK_BUDGET_RATIO = 0.25

_PARTY_QUERY_TOKENS: tuple[str, ...] = (
    "bên", "a", "bên", "b", "công", "ty", "đơn", "vị", "chủ", "đầu", "tư",
    "nhà", "thầu", "đối", "tác", "mã", "số", "thuế", "mst", "cccd",
    "căn", "cước", "dân", "cmnd", "chứng", "minh", "thuê", "bán", "mua",
    "bảo", "hiểm", "chúng", "tôi", "gồm",
    "đại", "diện", "pháp", "luật", "giám", "đốc", "ông", "bà", "chức", "vụ",
)
_PARTY_PHRASE_BOOSTS: tuple[tuple[str, float], ...] = (
    ("sau đây gọi là bên a", 5.5),
    ("sau đây gọi là bên b", 5.5),
    ("bên a:", 6.5),
    ("bên b:", 7.0),
    ("bên mua bảo hiểm", 5.0),
    ("doanh nghiệp bảo hiểm", 5.0),
    ("bên a", 2.0),
    ("bên b", 2.5),
    ("mã số thuế", 4.5),
    ("mst", 3.5),
    ("căn cước công dân", 4.5),
    ("căn cước", 4.0),
    ("chứng minh nhân dân", 4.0),
    ("cmnd", 4.0),
    ("người đại diện", 4.5),
    ("đại diện ông", 5.0),
    ("đại diện bà", 5.0),
    ("đại diện theo pháp luật", 4.5),
    ("đại diện pháp luật", 4.5),
    ("tổng giám đốc", 3.5),
    ("cccd", 3.5),
    ("bên cho thuê", 4.0),
    ("bên thuê", 4.0),
    ("bên bán", 3.5),
    ("bên mua", 3.5),
    ("bên ủy quyền", 4.0),
    ("bên uỷ quyền", 4.0),
    ("bên được ủy quyền", 4.0),
    ("bên được uỷ quyền", 4.0),
    ("chúng tôi gồm", 4.0),
    ("đối tác", 2.0),
    ("nhà thầu", 2.0),
    ("chủ đầu tư", 2.0),
)
_PARTY_HEADER_ANCHORS: tuple[str, ...] = (
    "sau đây gọi là bên a",
    "sau đây gọi là bên b",
    "bên a:",
    "bên b:",
    "bên a :",
    "bên b :",
    "bên cho thuê",
    "bên thuê",
    "bên mua bảo hiểm",
    "doanh nghiệp bảo hiểm",
    "bên ủy quyền",
    "bên uỷ quyền",
    "bên được ủy quyền",
    "bên được uỷ quyền",
    "chúng tôi gồm",
)

_TERMS_QUERY_TOKENS: tuple[str, ...] = (
    "giá", "trị", "hợp", "đồng", "tổng", "số", "tiền", "đồng", "vnđ", "vnd",
    "usd", "triệu", "tỷ", "ngày", "hiệu", "lực", "ký", "kết", "hôm", "nay",
    "tháng", "năm", "thanh", "toán", "tạm", "ứng", "nghiệm", "thu", "đợt",
    "phụ", "lục", "thời", "hạn", "hóa", "đơn", "phí", "bảo", "hiểm", "định",
    "kỳ", "đóng", "thuê", "cước", "gia", "công", "chuyển", "khoản",
)
_TERMS_PHRASE_BOOSTS: tuple[tuple[str, float], ...] = (
    ("giá trị hợp đồng", 5.5),
    ("tổng giá trị", 5.5),
    ("tổng phí bảo hiểm", 5.5),
    ("số tiền bảo hiểm", 5.5),
    ("phí bảo hiểm định kỳ", 4.5),
    ("định kỳ đóng phí", 5.0),
    ("phương thức thanh toán", 5.0),
    ("giá trị thanh toán", 4.5),
    ("giá trị chính thức", 4.5),
    ("tổng số tiền", 4.5),
    ("giá thuê", 4.5),
    ("tiền thuê", 4.0),
    ("giá cước", 4.5),
    ("tiền công gia công", 4.5),
    ("hạn mức tín dụng", 4.5),
    ("ngày hiệu lực", 5.0),
    ("có hiệu lực", 4.5),
    ("ngày ký kết", 4.0),
    ("hôm nay, ngày", 4.5),
    ("hôm nay ngày", 4.5),
    ("thời hạn thanh toán", 4.5),
    ("điều khoản thanh toán", 4.5),
    ("thanh toán", 3.0),
    ("tạm ứng", 2.5),
    ("nghiệm thu", 2.0),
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
        # Lưu các ứng viên tốt nhất theo từng nhóm tín hiệu con để tránh một loại điều khoản dài chiếm sạch ngân sách.
        party_decl_candidates: list[tuple[float, int]] = []
        terms_money_candidates: list[tuple[float, int]] = []
        terms_date_candidates: list[tuple[float, int]] = []
        terms_payment_candidates: list[tuple[float, int]] = []

        norm_texts: list[str] = []
        for idx, chunk in enumerate(chunks):
            norm_text = normalize_text(str(chunk.get("text") or ""))
            norm_texts.append(norm_text)
            bm25_norm = (float(raw_bm25[idx]) / max_bm25) * 3.0 if max_bm25 > 0.0 else 0.0
            kw_score = sum(weight for phrase, weight in phrase_boosts if phrase in norm_text)
            c_tokens = chunk_tokens[idx]

            extra_score = 0.0
            if group == "party":
                is_decl_header = bool(_PARTY_DECL_LINE_RE.match(norm_text)) and len(norm_text) <= 130
                has_kv_tax = bool(_PARTY_KV_TAX_RE.search(norm_text))
                has_kv_rep = bool(_PARTY_KV_REP_RE.search(norm_text))

                if is_decl_header:
                    # Ưu tiên mạnh các dòng khai báo thực sự (vd "Bên A: ...", "Bên B: ...") ở bất kỳ trang nào,
                    # kể cả khi tài liệu có nhiều trang bìa/mục lục phía trước.
                    extra_score += 7.5
                if has_kv_tax:
                    extra_score += 7.0
                if has_kv_rep:
                    extra_score += 5.5

                # Chống câu điều khoản nghĩa vụ dài nhắc đồng thời cả "bên a" và "bên b" chiếm chỗ dòng khai báo.
                if (
                    "bên a" in norm_text
                    and "bên b" in norm_text
                    and not is_decl_header
                    and not has_kv_tax
                    and len(norm_text) > 65
                ):
                    extra_score -= 3.5

                if idx < early_window:
                    extra_score += 1.5 * (1.0 - idx / max(1, early_window))

                if is_decl_header or has_kv_tax or has_kv_rep:
                    party_decl_candidates.append((bm25_norm + kw_score + extra_score, idx))
            elif group == "terms":
                has_money = bool(_MONEY_SIGNAL_RE.search(norm_text))
                has_date = bool(_DATE_SIGNAL_RE.search(norm_text))
                has_payment = bool(_PAYMENT_SIGNAL_RE.search(norm_text))

                if has_money:
                    extra_score += 5.5
                if has_date and any(
                    k in norm_text for k in ("hiệu lực", "hôm nay", "ký kết", "ngày lập", "ngày ký", "từ ngày")
                ):
                    extra_score += 5.0
                elif has_date and idx < max(early_window, int(0.25 * n_chunks)):
                    extra_score += 2.5
                if has_payment and (_HAS_DIGIT_RE.search(norm_text) or any(
                    k in norm_text for k in ("định kỳ", "hàng tháng", "hàng quý", "hàng năm", "chuyển khoản", "tiền mặt")
                )):
                    extra_score += 3.5

                if chunk.get("block_type") == "table_row" and _HAS_DIGIT_RE.search(norm_text):
                    extra_score += 1.5

                # Phạt nhẹ các đoạn quy tắc chung siêu dài không chứa số tiền hay ngày hiệu lực cụ thể
                # để tránh 8-10 đoạn định nghĩa dài nuốt hết ngân sách token của hợp đồng 20-40 trang.
                if c_tokens > 150 and not has_money and not has_date:
                    extra_score -= 2.5
                elif c_tokens <= 70 and (has_money or has_date):
                    extra_score += 1.5

                total_for_sub = bm25_norm + kw_score + extra_score
                if has_money:
                    terms_money_candidates.append((total_for_sub, idx))
                if has_date:
                    terms_date_candidates.append((total_for_sub, idx))
                if has_payment:
                    terms_payment_candidates.append((total_for_sub, idx))

            total_score = bm25_norm + kw_score + extra_score
            scored.append((total_score, idx))

        # Sắp xếp giảm dần theo điểm; ưu tiên chunk đầu nếu bằng điểm.
        scored.sort(key=lambda item: (-item[0], item[1]))
        # Xây dựng danh sách seed có bảo đảm bao phủ các tín hiệu con trước, rồi mới tới top-K chung.
        priority_seeds: list[int] = []
        if group == "party":
            party_decl_candidates.sort(key=lambda item: (-item[0], item[1]))
            priority_seeds.extend(idx for _s, idx in party_decl_candidates[:8])
        else:
            for bucket, quota in (
                (terms_money_candidates, 4),
                (terms_date_candidates, 3),
                (terms_payment_candidates, 3),
            ):
                bucket.sort(key=lambda item: (-item[0], item[1]))
                priority_seeds.extend(idx for _s, idx in bucket[:quota])

        seed_indices: list[int] = []
        seen_seed: set[int] = set()
        for idx in priority_seeds + [idx for _score, idx in scored[: self.top_k]]:
            if idx not in seen_seed:
                seen_seed.add(idx)
                seed_indices.append(idx)

        selected_idx_set: set[int] = set()
        used_tokens = 0
        single_chunk_soft_cap = max(180, int(budget * _MAX_SINGLE_CHUNK_BUDGET_RATIO))

        def _try_add(candidate_idx: int, *, allow_oversized: bool = False) -> bool:
            nonlocal used_tokens
            if candidate_idx < 0 or candidate_idx >= n_chunks or candidate_idx in selected_idx_set:
                return False
            cost = chunk_tokens[candidate_idx]
            # Tránh 1 chunk điều khoản chung quá lớn (>25% ngân sách) đẩy mất toàn bộ các seed quan trọng khác.
            if not allow_oversized and cost > single_chunk_soft_cap and selected_idx_set:
                return False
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
            _try_add(seed, allow_oversized=seed in priority_seeds)
            for offset in range(1, self.neighbor_window + 1):
                _try_add(seed - offset)
                _try_add(seed + offset)
            # Khi chunk neo là tiêu đề giới thiệu Bên A/Bên B (thường tách 6-10 dòng ngắn: tên, địa chỉ,
            # đại diện, chức vụ, tài khoản, CCCD/MST), mở rộng xuống dưới với các dòng ngắn để giữ trọn khối.
            if group == "party":
                seed_norm = norm_texts[seed]
                is_party_anchor = (
                    any(anchor in seed_norm for anchor in _PARTY_HEADER_ANCHORS)
                    or (bool(_PARTY_DECL_LINE_RE.match(seed_norm)) and len(seed_norm) <= 130)
                )
                if is_party_anchor:
                    forward_window = max(self.neighbor_window, 8)
                    for offset in range(self.neighbor_window + 1, forward_window + 1):
                        nxt = seed + offset
                        if nxt >= n_chunks:
                            break
                        if chunk_tokens[nxt] <= 75:
                            _try_add(nxt)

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
