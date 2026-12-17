"""Kiểm chứng trích dẫn và kiểm tra value-in-quote hoàn toàn bằng code thuần."""

from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass
import re

from rapidfuzz import fuzz

from app.core.config import get_setting
from app.extraction.schema import ExtractedField, FieldStatus, RawExtraction, VerifiedField
from app.guardrails.normalizers import (
    EntityType,
    classify_entity_by_tax_code,
    extract_money_candidates,
    extract_vn_date_candidates,
    normalize_company_name,
    normalize_person_name,
    normalize_tax_code,
    normalize_text,
    parse_money,
    parse_vn_date,
)

# Thứ tự chuẩn của 7 trường trích xuất giúp đầu ra VerifiedField luôn ổn định khi lưu và hiển thị.
EXTRACTION_FIELD_NAMES: tuple[str, ...] = (
    "party_a_name",
    "party_b_name",
    "party_b_tax_code",
    "party_b_legal_representative",
    "contract_value",
    "effective_date",
    "payment_terms",
)

_TAX_OR_ID_GROUP_RE = re.compile(
    r"\b\d{3,4}(?:\s+\d{3,4}){2,3}\b|\d+(?:\s*-\s*\d{3}\b)?"
)
# Định nghĩa lexical token theo mục 16.1 AGENTS.md: chuỗi chữ hoặc số Unicode liên tiếp;
# dấu câu, gạch dưới và khoảng trắng là ranh giới, không phụ thuộc tokenizer của LLM.
_LEXICAL_TOKEN_RE = re.compile(r"[^\W_]+", re.UNICODE)
_PAYMENT_PERCENT_RE = re.compile(r"(\d+(?:[.,]\d+)?)\s*(?:%|phần\s+trăm(?![a-zà-ỹ0-9]))")
_PAYMENT_NUM_UNIT_AFTER_RE = re.compile(
    r"(\d+(?:[.,]\d+)?)\s*(ngày|tháng|năm|tuần|giờ|đợt|lần)(?![a-zà-ỹ0-9])"
)
_PAYMENT_UNIT_BEFORE_NUM_RE = re.compile(r"(đợt|lần)\s+(\d+)(?![a-zà-ỹ0-9])")
_PAYMENT_ANY_NUMBER_RE = re.compile(r"\d+(?:[.,]\d+)?")


@dataclass(frozen=True)
class ChunkSpan:
    """Ánh xạ khoảng ký tự [start, end) trên chuỗi toàn văn chuẩn hóa về chunk và trang gốc."""

    start: int
    end: int
    chunk_id: int
    page: int | None


@dataclass(frozen=True)
class LexicalToken:
    """Một lexical token trên toàn văn chuẩn hóa kèm vị trí ký tự [start, end)."""

    start: int
    end: int
    text: str


@dataclass(frozen=True)
class IndexedDocument:
    """Tài liệu toàn văn đã chuẩn hóa kèm bảng offset ký tự và danh sách lexical token."""

    full_text: str
    spans: list[ChunkSpan]
    tokens: tuple[LexicalToken, ...] = ()


def _load_default_threshold() -> float:
    """Đọc CITATION_THRESHOLD từ cấu hình (.env) để giữ một nguồn ngưỡng duy nhất."""
    raw = get_setting("CITATION_THRESHOLD", "85")
    try:
        return float(raw) if raw is not None else 85.0
    except ValueError as error:
        raise ValueError(f"CITATION_THRESHOLD không hợp lệ: {raw!r}") from error


def _build_indexed_document(chunks: Sequence[dict]) -> IndexedDocument:
    """Chuẩn hóa từng chunk, ghép thành chuỗi toàn văn và dựng bảng offset tương ứng."""
    parts: list[str] = []
    spans: list[ChunkSpan] = []
    cursor = 0

    for chunk in chunks:
        norm_chunk = normalize_text(str(chunk.get("text") or ""))
        # Bỏ qua chunk rỗng sau chuẩn hóa để tránh chèn khoảng trắng thừa làm lệch offset.
        if not norm_chunk:
            continue
        if parts:
            parts.append(" ")
            cursor += 1
        start = cursor
        end = start + len(norm_chunk)
        parts.append(norm_chunk)
        spans.append(
            ChunkSpan(
                start=start,
                end=end,
                chunk_id=int(chunk["chunk_id"]),
                page=chunk.get("page"),
            )
        )
        cursor = end

    full_text = "".join(parts)
    tokens = tuple(
        LexicalToken(start=m.start(), end=m.end(), text=m.group(0))
        for m in _LEXICAL_TOKEN_RE.finditer(full_text)
    )
    return IndexedDocument(full_text=full_text, spans=spans, tokens=tokens)


def _map_char_span_to_token_span(
    span_start: int,
    span_end: int,
    tokens: Sequence[LexicalToken],
) -> tuple[int | None, int | None]:
    """Ánh xạ khoảng ký tự [span_start, span_end) sang chỉ số lexical token 0-based [token_start, token_end)."""
    if not tokens or span_end <= span_start:
        return None, None
    # Dùng tìm kiếm nhị phân theo điểm kết thúc/bắt đầu để giữ độ phức tạp O(log N) trên hợp đồng dài.
    low, high = 0, len(tokens)
    while low < high:
        mid = (low + high) // 2
        if tokens[mid].end <= span_start:
            low = mid + 1
        else:
            high = mid

    if low >= len(tokens) or tokens[low].start >= span_end:
        return None, None

    token_start = low
    token_end = low
    while token_end < len(tokens) and tokens[token_end].start < span_end:
        token_end += 1
    return token_start, token_end


def _build_evidence_context(
    full_text: str,
    span_start: int,
    span_end: int,
    tokens: Sequence[LexicalToken],
    token_start: int | None,
    token_end: int | None,
    window_tokens: int = 18,
) -> dict[str, str] | None:
    """Trích ngữ cảnh xung quanh đoạn khớp để UI tô sáng vị trí trích dẫn."""
    if not full_text or span_end <= span_start:
        return None
    if token_start is not None and token_end is not None and tokens:
        ctx_start_idx = max(0, token_start - window_tokens)
        ctx_end_idx = min(len(tokens), token_end + window_tokens)
        before_start = tokens[ctx_start_idx].start if ctx_start_idx < token_start else span_start
        after_end = tokens[ctx_end_idx - 1].end if ctx_end_idx > token_end else span_end
    else:
        before_start = max(0, span_start - 100)
        after_end = min(len(full_text), span_end + 100)

    return {
        "before": full_text[before_start:span_start],
        "match": full_text[span_start:span_end],
        "after": full_text[span_end:after_end],
    }


def _normalize_payment_number(raw_num: str) -> str:
    """Chuẩn hóa số nguyên/thập phân trong điều khoản thanh toán (vd '02' -> '2', '40,5' -> '40.5')."""
    cleaned = raw_num.replace(",", ".")
    if "." in cleaned:
        int_part, frac_part = cleaned.split(".", 1)
        int_norm = str(int(int_part)) if int_part.isdigit() else int_part
        frac_norm = frac_part.rstrip("0")
        return f"{int_norm}.{frac_norm}" if frac_norm else int_norm
    return str(int(cleaned)) if cleaned.isdigit() else cleaned


def _extract_payment_numeric_constraints(text: str) -> tuple[Counter[str], Counter[str]]:
    """Trích ràng buộc số học (kèm đơn vị như %, ngày, đợt và các con số độc lập) từ điều khoản thanh toán."""
    norm = normalize_text(text)
    typed_tokens: list[str] = []
    for match in _PAYMENT_PERCENT_RE.finditer(norm):
        typed_tokens.append(f"{_normalize_payment_number(match.group(1))}%")
    for match in _PAYMENT_NUM_UNIT_AFTER_RE.finditer(norm):
        typed_tokens.append(f"{_normalize_payment_number(match.group(1))}_{match.group(2)}")
    for match in _PAYMENT_UNIT_BEFORE_NUM_RE.finditer(norm):
        typed_tokens.append(f"{_normalize_payment_number(match.group(2))}_{match.group(1)}")
    all_numbers = [_normalize_payment_number(m.group(0)) for m in _PAYMENT_ANY_NUMBER_RE.finditer(norm)]
    return Counter(typed_tokens), Counter(all_numbers)


def _expand_to_token_boundaries(full_text: str, start: int, end: int) -> tuple[int, int]:
    """Khôi phục trọn từ/số nếu vị trí khớp của rapidfuzz cắt ngang giữa một token."""
    # partial_ratio_alignment căn theo độ dài quote của LLM; nếu quote bị thiếu dấu câu (vd thiếu ':')
    # thì dest_end có thể cắt hụt chữ số/ký tự cuối. Chỉ nới qua ký tự không phải khoảng trắng để không
    # vô tình kéo thêm từ hay con số từ câu kế bên vào vùng kiểm tra value-in-quote.
    while start > 0 and start < end and not full_text[start].isspace() and not full_text[start - 1].isspace():
        start -= 1
    while end > start and end < len(full_text) and not full_text[end - 1].isspace() and not full_text[end].isspace():
        end += 1
    return start, end


def _locate_chunk(span_start: int, spans: Sequence[ChunkSpan]) -> tuple[int | None, int | None]:
    """Suy ra chunk_id và page từ vị trí bắt đầu đoạn khớp trong chuỗi toàn văn."""
    # Quy ước quote vắt qua hai chunk (Lựa chọn 1): lấy chunk chứa vị trí bắt đầu (span_start)
    # và lấy số trang theo chunk đó. Lý do: giữ nguyên schema VerifiedField (chunk_id: int | None,
    # page: int | None) theo mục 6 của AGENTS.md, đồng thời trỏ đúng tới điểm bắt đầu trích dẫn.
    for span in spans:
        if span.start <= span_start < span.end:
            return span.chunk_id, span.page
    # Nếu vị trí bắt đầu rơi đúng vào dấu cách nối giữa hai chunk thì lấy chunk ngay sau nó.
    for span in spans:
        if span.end > span_start:
            return span.chunk_id, span.page
    return None, None


def _find_quote_match(norm_quote: str, full_text: str) -> tuple[float, int, int]:
    """Tìm vị trí đoạn văn bản gốc khớp nhất với quote đã chuẩn hóa."""
    if not norm_quote or not full_text:
        return 0.0, 0, 0

    # partial_ratio có tính đối xứng: nếu quote bịa dài hơn cả văn bản ngắn thì nó lại tìm văn bản
    # bên trong quote và trả 100 điểm. Dùng ratio toàn chuỗi khi quote dài hơn văn bản để chặn lỗi này.
    if len(norm_quote) > len(full_text):
        return float(fuzz.ratio(norm_quote, full_text)), 0, len(full_text)

    alignment = fuzz.partial_ratio_alignment(norm_quote, full_text)
    if alignment is None:
        return 0.0, 0, 0
    start, end = _expand_to_token_boundaries(full_text, alignment.dest_start, alignment.dest_end)
    return float(alignment.score), start, end


def _is_value_in_matched_text(
    field_name: str,
    value: str,
    matched_text: str,
    threshold: float,
    party_b_entity_type: EntityType = EntityType.UNKNOWN,
) -> bool:
    """Kiểm tra giá trị có thực sự nằm trong đoạn văn gốc tại vị trí khớp hay không."""
    if field_name == "contract_value":
        expected_money = parse_money(value)
        if expected_money is None:
            return False
        return expected_money in extract_money_candidates(matched_text)

    if field_name == "effective_date":
        expected_date = parse_vn_date(value)
        if expected_date is None:
            return False
        return expected_date in extract_vn_date_candidates(matched_text)

    if field_name == "party_b_tax_code":
        tax_digits = normalize_tax_code(value)
        if not tax_digits:
            return False
        # Trích các cụm mã số trong đoạn khớp rồi chuẩn hóa từng cụm để phân biệt đúng
        # MST công ty 10/13 số với CCCD cá nhân 12 số (tránh 10 số đầu khớp nhầm CCCD 12 số).
        matched_codes = {
            normalize_tax_code(token)
            for token in _TAX_OR_ID_GROUP_RE.findall(matched_text)
        }
        return tax_digits in matched_codes

    if field_name == "party_a_name":
        norm_value = normalize_company_name(value)
        if not norm_value:
            return False
        return norm_value in normalize_company_name(matched_text)

    if field_name == "party_b_name":
        # Nếu MST/CCCD xác định Bên B là cá nhân (12 số) thì chuẩn hóa theo tên người;
        # ngược lại chuẩn hóa theo tên doanh nghiệp (áp dụng synonyms.json Việt/Anh).
        if party_b_entity_type == EntityType.INDIVIDUAL:
            norm_value = normalize_person_name(value)
            return bool(norm_value) and norm_value in normalize_person_name(matched_text)
        norm_value = normalize_company_name(value)
        return bool(norm_value) and norm_value in normalize_company_name(matched_text)

    if field_name == "party_b_legal_representative":
        norm_value = normalize_person_name(value)
        if not norm_value:
            return False
        return norm_value in normalize_person_name(matched_text)

    if field_name == "payment_terms":
        norm_value = normalize_text(value)
        norm_matched = normalize_text(matched_text)
        if not norm_value or not norm_matched:
            return False
        # Nếu value dài hơn đoạn khớp gốc thì không thể chỉ là đoạn trích bỏ nhãn; dùng ratio toàn chuỗi.
        fuzzy_ok = (
            fuzz.ratio(norm_value, norm_matched) >= threshold
            if len(norm_value) > len(norm_matched)
            else fuzz.partial_ratio(norm_value, norm_matched) >= threshold
        )
        if not fuzzy_ok:
            return False
        # V2 (Phương án 3A): khóa chính xác các thông số số học trọng yếu (%, số ngày, số đợt)
        # vì partial_ratio dễ cho qua lỗi sai 1 chữ số (vd '15 ngày' vs '25 ngày', '40%' vs '50%').
        val_typed, val_nums = _extract_payment_numeric_constraints(norm_value)
        tgt_typed, tgt_nums = _extract_payment_numeric_constraints(norm_matched)
        if any(tgt_typed[tok] < cnt for tok, cnt in val_typed.items()):
            return False
        if any(tgt_nums[num] < cnt for num, cnt in val_nums.items()):
            return False
        return True

    norm_value = normalize_text(value)
    return bool(norm_value) and norm_value in normalize_text(matched_text)


class CitationVerifier:
    """Bộ kiểm chứng trích dẫn hai lớp: tồn tại quote và value-in-quote trên văn bản gốc."""

    def __init__(self, threshold: float | None = None) -> None:
        self.threshold = float(threshold) if threshold is not None else _load_default_threshold()

    def verify_field(
        self,
        field_name: str,
        extracted: ExtractedField,
        document: IndexedDocument,
        party_b_entity_type: EntityType = EntityType.UNKNOWN,
    ) -> VerifiedField:
        """Kiểm chứng một trường trích xuất dựa trên tài liệu đã chuẩn hóa và lập chỉ mục."""
        if extracted.value is None:
            return VerifiedField(
                name=field_name,
                value=None,
                quote=extracted.quote,
                status=FieldStatus.NOT_PRESENT,
                match_score=None,
                page=None,
                chunk_id=None,
            )

        norm_quote = normalize_text(extracted.quote) if extracted.quote else ""
        if not norm_quote:
            return VerifiedField(
                name=field_name,
                value=extracted.value,
                quote=extracted.quote,
                status=FieldStatus.QUOTE_NOT_FOUND,
                match_score=None,
                page=None,
                chunk_id=None,
            )

        score, span_start, span_end = _find_quote_match(norm_quote, document.full_text)
        if score < self.threshold:
            return VerifiedField(
                name=field_name,
                value=extracted.value,
                quote=extracted.quote,
                status=FieldStatus.QUOTE_NOT_FOUND,
                match_score=score,
                page=None,
                chunk_id=None,
            )

        chunk_id, page = _locate_chunk(span_start, document.spans)
        token_start, token_end = _map_char_span_to_token_span(
            span_start, span_end, document.tokens
        )
        evidence_context = _build_evidence_context(
            document.full_text,
            span_start,
            span_end,
            document.tokens,
            token_start,
            token_end,
        )
        # Kiểm tra cả hai chiều để bịt lỗ hổng:
        # 1) Kiểm tra trên đoạn văn gốc tại vị trí khớp (chống LLM sửa chữ số/tên trong quote).
        # 2) Kiểm tra trên chính chuỗi quote LLM trích (chặn quote bị cắt cụt mất phần giá trị).
        matched_text = document.full_text[span_start:span_end]
        value_in_doc_span = _is_value_in_matched_text(
            field_name,
            extracted.value,
            matched_text,
            self.threshold,
            party_b_entity_type=party_b_entity_type,
        )
        value_in_llm_quote = _is_value_in_matched_text(
            field_name,
            extracted.value,
            norm_quote,
            self.threshold,
            party_b_entity_type=party_b_entity_type,
        )
        if not (value_in_doc_span and value_in_llm_quote):
            return VerifiedField(
                name=field_name,
                value=extracted.value,
                quote=extracted.quote,
                status=FieldStatus.VALUE_NOT_IN_QUOTE,
                match_score=score,
                page=page,
                chunk_id=chunk_id,
                token_start=token_start,
                token_end=token_end,
                evidence_context=evidence_context,
            )

        return VerifiedField(
            name=field_name,
            value=extracted.value,
            quote=extracted.quote,
            status=FieldStatus.VERIFIED,
            match_score=score,
            page=page,
            chunk_id=chunk_id,
            token_start=token_start,
            token_end=token_end,
            evidence_context=evidence_context,
        )

    def verify(
        self,
        raw_extraction: RawExtraction,
        chunks: Sequence[dict],
    ) -> list[VerifiedField]:
        """Kiểm chứng toàn bộ 7 trường trích xuất trên danh sách chunk của tài liệu."""
        document = _build_indexed_document(chunks)
        # Suy loại chủ thể Bên B từ mã số thuế / CCCD để chọn chuẩn hóa phù hợp khi kiểm tra party_b_name.
        party_b_entity_type = classify_entity_by_tax_code(raw_extraction.party_b_tax_code.value)
        results: list[VerifiedField] = []
        for field_name in EXTRACTION_FIELD_NAMES:
            extracted = getattr(raw_extraction, field_name)
            results.append(
                self.verify_field(
                    field_name,
                    extracted,
                    document,
                    party_b_entity_type=party_b_entity_type,
                )
            )
        return results


def verify_citations(
    raw_extraction: RawExtraction,
    chunks: Sequence[dict],
    threshold: float | None = None,
) -> list[VerifiedField]:
    """Hàm tiện ích chạy CitationVerifier với ngưỡng cấu hình hoặc ngưỡng truyền vào."""
    return CitationVerifier(threshold=threshold).verify(raw_extraction, chunks)
