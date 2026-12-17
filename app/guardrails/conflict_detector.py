"""Bộ phát hiện mâu thuẫn nội tại giữa các điều khoản trong cùng hợp đồng bằng code thuần."""

from __future__ import annotations

import re
from collections import defaultdict
from collections.abc import Sequence
from datetime import date
from decimal import Decimal

from app.extraction.schema import AuditItem, FieldStatus, VerifiedField
from app.guardrails.normalizers import (
    MoneyAmount,
    extract_money_candidates,
    extract_vn_date_candidates,
    normalize_tax_code,
    normalize_text,
)

# Từ khóa neo phạm vi nghiệp vụ cho từng trường (Phương án 2A: Anchor-keyword + Context-scoped)
# nhằm hạn chế báo động giả trên hợp đồng thật có nhiều bảng giá, đợt thanh toán hoặc ngày cấp GPKD.
_VALUE_ANCHOR_KEYWORDS: tuple[str, ...] = (
    "giá trị hợp đồng",
    "tổng giá trị",
    "tổng số tiền",
    "trị giá hợp đồng",
    "giá trị thanh toán",
    "giá trị chính thức",
    "dự toán",
)
_VALUE_EXCLUSION_KEYWORDS: tuple[str, ...] = (
    "tạm ứng",
    "đợt 1",
    "đợt 2",
    "đợt 3",
    "phạt vi phạm",
    "tiền phạt",
    "thuế vat",
    "thuế gtgt",
    "đơn giá",
    "vốn điều lệ",
    "bảo lãnh",
    "ký quỹ",
)

_TAX_ANCHOR_KEYWORDS: tuple[str, ...] = (
    "mã số thuế",
    "mst",
    "mã tham chiếu",
    "tax code",
)
_TAX_EXCLUSION_KEYWORDS: tuple[str, ...] = (
    "tài khoản",
    "stk",
    "số điện thoại",
    "điện thoại",
    "fax",
    "hotline",
)
_TAX_CANDIDATE_RE = re.compile(r"\b\d{10}(?:\s*-\s*\d{3})?\b")

_DATE_ANCHOR_KEYWORDS: tuple[str, ...] = (
    "ngày hiệu lực",
    "hiệu lực kể từ",
    "ngày ký kết",
    "hợp đồng có hiệu lực",
    "ký kết ngày",
    "hôm nay, ngày",
)
_DATE_EXCLUSION_KEYWORDS: tuple[str, ...] = (
    "cấp ngày",
    "ngày cấp",
    "đkkd",
    "đăng ký kinh doanh",
    "giấy phép",
    "cmnd",
    "cccd",
    "nghiệm thu",
    "hết hạn",
    "chấm dứt",
    "sinh ngày",
)

_CLAUSE_SPLIT_RE = re.compile(r"[;\n]+|(?<=\.)\s+(?=[a-zà-ỹ0-9])")


def _split_clauses(normalized_text: str) -> list[str]:
    """Tách chunk thành các mệnh đề nhỏ hơn để tránh lẫn lộn phần tổng giá trị và phần tạm ứng."""
    parts = [part.strip() for part in _CLAUSE_SPLIT_RE.split(normalized_text)]
    return [part for part in parts if part]


def _format_location_tag(chunk: dict) -> str:
    page = chunk.get("page")
    chunk_id = chunk.get("chunk_id")
    if page is not None and chunk_id is not None:
        return f"Trang {page}, đoạn #{chunk_id}"
    if chunk_id is not None:
        return f"Đoạn #{chunk_id}"
    return "không rõ vị trí"


def _is_meaningful_contract_money(money: MoneyAmount) -> bool:
    """Loại bỏ các số nhỏ bị regex tiền tệ bắt nhầm từ số mục/số phụ lục (vd 'Phụ lục 01')."""
    if money.currency == "VND":
        return money.amount >= Decimal("100000")
    return money.amount >= Decimal("100")


class CrossClauseConflictDetector:
    """Phát hiện mâu thuẫn nội tại (nhiều giá trị tiền/MST/ngày khác nhau) bằng code thuần."""

    def detect(
        self,
        chunks: Sequence[dict],
        verified_fields: Sequence[VerifiedField] = (),
    ) -> list[AuditItem]:
        """Quét các chunk theo từ khóa neo và đối chiếu với các trường đã kiểm chứng."""
        field_map = {vf.name: vf for vf in verified_fields}
        items: list[AuditItem] = []

        value_conflict = self._detect_value_conflict(chunks, field_map.get("contract_value"))
        if value_conflict is not None:
            items.append(value_conflict)

        tax_conflict = self._detect_tax_code_conflict(chunks, field_map.get("party_b_tax_code"))
        if tax_conflict is not None:
            items.append(tax_conflict)

        date_conflict = self._detect_effective_date_conflict(chunks, field_map.get("effective_date"))
        if date_conflict is not None:
            items.append(date_conflict)

        return items

    def _detect_value_conflict(
        self,
        chunks: Sequence[dict],
        verified_val: VerifiedField | None,
    ) -> AuditItem | None:
        """Phát hiện nhiều mức tổng giá trị hợp đồng/dự toán mâu thuẫn trong cùng tài liệu."""
        occurrences: dict[MoneyAmount, list[str]] = defaultdict(list)

        for chunk in chunks:
            norm = normalize_text(str(chunk.get("text") or ""))
            if not norm:
                continue
            for clause in _split_clauses(norm):
                has_anchor = any(kw in clause for kw in _VALUE_ANCHOR_KEYWORDS)
                if not has_anchor:
                    continue
                # Nếu mệnh đề nhắc chi tiết tạm ứng/từng đợt/VAT mà không nói về tổng giá trị chính thức -> bỏ qua.
                has_exclusion = any(ex in clause for ex in _VALUE_EXCLUSION_KEYWORDS)
                has_strong_total = any(
                    strong in clause
                    for strong in ("giá trị hợp đồng", "tổng giá trị", "giá trị chính thức", "dự toán")
                )
                if has_exclusion and not has_strong_total:
                    continue

                candidates = [
                    m for m in extract_money_candidates(clause) if _is_meaningful_contract_money(m)
                ]
                if not candidates:
                    continue
                # Gộp trùng trong cùng một mệnh đề (vd "1.150.000.000 VNĐ (Bằng chữ: 1 tỷ 150 triệu đồng)").
                for money in dict.fromkeys(candidates):
                    occurrences[money].append(_format_location_tag(chunk))

        if len(occurrences) < 2:
            return None

        extracted_val = verified_val.value if verified_val and verified_val.status == FieldStatus.VERIFIED else None
        summary_parts = [
            f"{m.amount:,.0f} {m.currency} ({', '.join(dict.fromkeys(locs))})"
            for m, locs in occurrences.items()
        ]
        return AuditItem(
            error_type="INTERNAL_CONFLICT",
            field_name="contract_value",
            extracted_value=extracted_val,
            expected_value=None,
            detail=(
                "Phát hiện nhiều giá trị hợp đồng/dự toán mâu thuẫn trong cùng tài liệu: "
                + "; ".join(summary_parts)
                + "."
            ),
        )

    def _detect_tax_code_conflict(
        self,
        chunks: Sequence[dict],
        verified_tax: VerifiedField | None,
    ) -> AuditItem | None:
        """Phát hiện nhiều mã số thuế Bên B / mã tham chiếu khác nhau trong tài liệu (đã loại MST Bên A)."""
        party_a_codes: set[str] = set()
        party_b_occurrences: dict[str, list[str]] = defaultdict(list)
        current_section = "other"

        for chunk in chunks:
            norm = normalize_text(str(chunk.get("text") or ""))
            if not norm:
                continue

            mentions_a = "bên a" in norm
            mentions_b = "bên b" in norm or "đối tác" in norm or "nhà thầu" in norm
            if mentions_a and not mentions_b:
                current_section = "party_a"
            elif mentions_b and not mentions_a:
                current_section = "party_b"

            if not any(kw in norm for kw in _TAX_ANCHOR_KEYWORDS):
                continue
            if any(ex in norm for ex in _TAX_EXCLUSION_KEYWORDS):
                continue

            raw_matches = _TAX_CANDIDATE_RE.findall(norm)
            if not raw_matches:
                continue

            is_party_a_line = mentions_a or (current_section == "party_a" and not mentions_b)
            for raw_code in raw_matches:
                norm_code = normalize_tax_code(raw_code)
                if len(norm_code) != 10:
                    continue
                if is_party_a_line:
                    party_a_codes.add(norm_code)
                else:
                    party_b_occurrences[norm_code].append(_format_location_tag(chunk))

        # Loại trừ mã số thuế của Bên A nếu vô tình xuất hiện ở đoạn văn khác.
        for a_code in party_a_codes:
            party_b_occurrences.pop(a_code, None)

        if len(party_b_occurrences) < 2:
            return None

        extracted_val = verified_tax.value if verified_tax and verified_tax.status == FieldStatus.VERIFIED else None
        summary_parts = [
            f"{code} ({', '.join(dict.fromkeys(locs))})"
            for code, locs in party_b_occurrences.items()
        ]
        return AuditItem(
            error_type="INTERNAL_CONFLICT",
            field_name="party_b_tax_code",
            extracted_value=extracted_val,
            expected_value=None,
            detail=(
                "Phát hiện nhiều mã số thuế Bên B / mã tham chiếu mâu thuẫn trong cùng tài liệu: "
                + "; ".join(summary_parts)
                + "."
            ),
        )

    def _detect_effective_date_conflict(
        self,
        chunks: Sequence[dict],
        verified_date: VerifiedField | None,
    ) -> AuditItem | None:
        """Phát hiện nhiều ngày ký kết / ngày hiệu lực mâu thuẫn trong cùng tài liệu."""
        occurrences: dict[date, list[str]] = defaultdict(list)

        for chunk in chunks:
            norm = normalize_text(str(chunk.get("text") or ""))
            if not norm:
                continue
            for clause in _split_clauses(norm):
                if not any(kw in clause for kw in _DATE_ANCHOR_KEYWORDS):
                    continue
                if any(ex in clause for ex in _DATE_EXCLUSION_KEYWORDS):
                    continue
                dates = extract_vn_date_candidates(clause)
                for parsed_date in dict.fromkeys(dates):
                    occurrences[parsed_date].append(_format_location_tag(chunk))

        if len(occurrences) < 2:
            return None

        extracted_val = (
            verified_date.value if verified_date and verified_date.status == FieldStatus.VERIFIED else None
        )
        summary_parts = [
            f"{d.isoformat()} ({', '.join(dict.fromkeys(locs))})"
            for d, locs in occurrences.items()
        ]
        return AuditItem(
            error_type="INTERNAL_CONFLICT",
            field_name="effective_date",
            extracted_value=extracted_val,
            expected_value=None,
            detail=(
                "Phát hiện nhiều ngày ký kết / hiệu lực mâu thuẫn trong cùng tài liệu: "
                + "; ".join(summary_parts)
                + "."
            ),
        )
