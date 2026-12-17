"""Kết xuất bản xem trước đầy đủ tài liệu (PDF/DOCX) kèm tô sáng 2 màu cho Quote và Value."""

from __future__ import annotations

import base64
import html
import io
import re
from collections.abc import Sequence
from pathlib import Path
from typing import Any

import pdfplumber
import pypdfium2
from PIL import Image, ImageDraw
from rapidfuzz import fuzz

from app.guardrails.normalizers import normalize_text
from app.parsing.document_parser import parse_document

# Màu tô sáng tách biệt giữa đoạn trích dẫn gốc (Vàng ấm) và giá trị trích xuất (Xanh ngọc)
QUOTE_FILL_RGBA: tuple[int, int, int, int] = (254, 240, 138, 125)
QUOTE_OUTLINE_RGBA: tuple[int, int, int, int] = (217, 119, 6, 215)
VALUE_FILL_RGBA: tuple[int, int, int, int] = (110, 231, 183, 175)
VALUE_OUTLINE_RGBA: tuple[int, int, int, int] = (5, 150, 105, 240)

QUOTE_MARK_STYLE = (
    "background-color: #fef08a; border-bottom: 2px solid #d97706; "
    "padding: 1px 3px; border-radius: 3px;"
)
VALUE_MARK_STYLE = (
    "background-color: #86efac; border-bottom: 2px solid #059669; "
    "padding: 1px 4px; border-radius: 3px; font-weight: 700; color: #064e3b;"
)

_NON_WHITESPACE_RE = re.compile(r"\S+")


def _filter_candidate_fields(
    fields: Sequence[dict[str, Any]],
    selected_field: str | None = None,
) -> list[dict[str, Any]]:
    """Chọn các trường có quote để tô sáng: hoặc trường đang chọn, hoặc tất cả trường VERIFIED."""
    candidates: list[dict[str, Any]] = []
    for field in fields:
        quote = str(field.get("quote") or "").strip()
        if not quote:
            continue
        if selected_field:
            if field.get("name") == selected_field:
                candidates.append(field)
        elif field.get("status") == "VERIFIED":
            candidates.append(field)
    return candidates


def _digits_only(text: str) -> str:
    return re.sub(r"\D", "", text)


def _map_char_range_to_tokens(
    spans: Sequence[tuple[int, int, int]],
    dest_start: int,
    dest_end: int,
) -> tuple[int, int] | None:
    """Quy đổi khoảng ký tự [dest_start, dest_end) trên chuỗi ghép về (token_đầu, token_cuối) bao gồm."""
    overlapping = [
        orig_idx
        for char_start, char_end, orig_idx in spans
        if char_end > dest_start and char_start < dest_end
    ]
    if not overlapping:
        return None
    return min(overlapping), max(overlapping)


def find_token_span(
    tokens: Sequence[str],
    target_text: str,
    *,
    min_score: float = 70.0,
) -> tuple[int, int] | None:
    """Tìm khoảng chỉ số token [start, end] (bao gồm) khớp target_text trong danh sách token gốc."""
    target_norm = normalize_text(target_text)
    if not target_norm or not tokens:
        return None

    norm_parts: list[str] = []
    char_spans: list[tuple[int, int, int]] = []
    cursor = 0

    for orig_idx, raw_token in enumerate(tokens):
        token_norm = normalize_text(raw_token)
        if not token_norm:
            continue
        if norm_parts:
            cursor += 1  # Khoảng trắng ngăn cách giữa các token
        start_pos = cursor
        end_pos = start_pos + len(token_norm)
        norm_parts.append(token_norm)
        char_spans.append((start_pos, end_pos, orig_idx))
        cursor = end_pos

    if not norm_parts:
        return None

    joined_norm = " ".join(norm_parts)

    # 1. Ưu tiên khớp chính xác chuỗi con đã chuẩn hóa để giữ ranh giới gọn gàng nhất
    exact_idx = joined_norm.find(target_norm)
    if exact_idx != -1:
        return _map_char_range_to_tokens(char_spans, exact_idx, exact_idx + len(target_norm))

    # 2. Fallback so khớp mờ khi PDF ngắt dòng/chèn khoảng trắng khác nhẹ với quote của LLM
    alignment = fuzz.partial_ratio_alignment(target_norm, joined_norm)
    if alignment is not None and alignment.score >= min_score:
        mapped = _map_char_range_to_tokens(
            char_spans, alignment.dest_start, alignment.dest_end
        )
        if mapped is not None:
            return mapped

    # 3. Fallback chỉ giữ chữ số cho MST hoặc giá trị tiền tệ có dấu phân cách khác nhau
    target_digits = _digits_only(target_norm)
    if len(target_digits) >= 4:
        digit_parts: list[str] = []
        digit_spans: list[tuple[int, int, int]] = []
        d_cursor = 0
        for orig_idx, raw_token in enumerate(tokens):
            tok_digits = _digits_only(raw_token)
            if not tok_digits:
                continue
            start_pos = d_cursor
            end_pos = start_pos + len(tok_digits)
            digit_parts.append(tok_digits)
            digit_spans.append((start_pos, end_pos, orig_idx))
            d_cursor = end_pos
        joined_digits = "".join(digit_parts)
        d_idx = joined_digits.find(target_digits)
        if d_idx != -1:
            return _map_char_range_to_tokens(digit_spans, d_idx, d_idx + len(target_digits))

    return None


def _merge_word_boxes_by_line(
    words: Sequence[dict[str, Any]],
    *,
    pad: float = 2.0,
) -> list[tuple[float, float, float, float]]:
    """Gộp các hộp từ liên tiếp trên cùng một dòng thành dải chữ nhật mượt để tô sáng."""
    if not words:
        return []

    boxes: list[tuple[float, float, float, float]] = []
    cur_x0 = float(words[0]["x0"])
    cur_top = float(words[0]["top"])
    cur_x1 = float(words[0]["x1"])
    cur_bottom = float(words[0]["bottom"])

    for word in words[1:]:
        w_top = float(word["top"])
        w_x0 = float(word["x0"])
        w_x1 = float(word["x1"])
        w_bottom = float(word["bottom"])

        # Khác dòng (chênh lệch trục y > 4pt) hoặc nhảy cột xa -> tách thành hộp mới
        if abs(w_top - cur_top) <= 4.0 and w_x0 >= cur_x0 - 2.0:
            cur_x0 = min(cur_x0, w_x0)
            cur_top = min(cur_top, w_top)
            cur_x1 = max(cur_x1, w_x1)
            cur_bottom = max(cur_bottom, w_bottom)
        else:
            boxes.append((cur_x0 - pad, cur_top - pad, cur_x1 + pad, cur_bottom + pad))
            cur_x0, cur_top, cur_x1, cur_bottom = w_x0, w_top, w_x1, w_bottom

    boxes.append((cur_x0 - pad, cur_top - pad, cur_x1 + pad, cur_bottom + pad))
    return boxes


def _draw_boxes(
    draw: ImageDraw.ImageDraw,
    boxes: Sequence[tuple[float, float, float, float]],
    *,
    scale: float,
    fill: tuple[int, int, int, int],
    outline: tuple[int, int, int, int],
) -> None:
    """Vẽ các hình chữ nhật tô sáng lên overlay RGBA theo tỷ lệ scale render."""
    for x0, top, x1, bottom in boxes:
        coords = (x0 * scale, top * scale, x1 * scale, bottom * scale)
        draw.rectangle(coords, fill=fill, outline=outline, width=2)


def render_pdf_preview(
    file_path: str | Path,
    fields: Sequence[dict[str, Any]],
    *,
    selected_field: str | None = None,
    scale: float = 1.5,
) -> dict[str, Any]:
    """Kết xuất toàn bộ trang PDF thành ảnh PNG (base64) kèm tô sáng Quote (vàng) và Value (xanh)."""
    path = Path(file_path)
    if not path.is_file():
        raise FileNotFoundError(path)

    candidates = _filter_candidate_fields(fields, selected_field=selected_field)
    pages_payload: list[dict[str, Any]] = []

    with pdfplumber.open(path) as plumber_pdf:
        pdfium_doc = pypdfium2.PdfDocument(str(path))
        try:
            total_pages = len(pdfium_doc)
            for page_idx in range(total_pages):
                page_no = page_idx + 1
                base_img = pdfium_doc[page_idx].render(scale=scale).to_pil().convert("RGBA")
                overlay = Image.new("RGBA", base_img.size, (0, 0, 0, 0))
                draw = ImageDraw.Draw(overlay)

                words: list[dict[str, Any]] = []
                if page_idx < len(plumber_pdf.pages):
                    words = plumber_pdf.pages[page_idx].extract_words(
                        x_tolerance=2.0,
                        y_tolerance=3.0,
                    )

                word_texts = [str(w.get("text") or "") for w in words]
                matched_fields: list[str] = []

                if word_texts:
                    for field in candidates:
                        field_page = field.get("page")
                        if field_page is not None and int(field_page) != page_no:
                            continue

                        quote = str(field.get("quote") or "").strip()
                        quote_span = find_token_span(word_texts, quote, min_score=75.0)
                        if quote_span is None:
                            continue

                        field_name = str(field.get("name") or "")
                        if field_name and field_name not in matched_fields:
                            matched_fields.append(field_name)

                        q_start, q_end = quote_span
                        quote_boxes = _merge_word_boxes_by_line(words[q_start : q_end + 1])
                        _draw_boxes(
                            draw,
                            quote_boxes,
                            scale=scale,
                            fill=QUOTE_FILL_RGBA,
                            outline=QUOTE_OUTLINE_RGBA,
                        )

                        # Tô sáng Value đè bên trong phạm vi Quote để thấy rõ cả ngữ cảnh lẫn giá trị
                        raw_value = field.get("value")
                        if raw_value is not None and str(raw_value).strip():
                            sub_tokens = word_texts[q_start : q_end + 1]
                            val_rel_span = find_token_span(
                                sub_tokens,
                                str(raw_value),
                                min_score=70.0,
                            )
                            if val_rel_span is not None:
                                v_start = q_start + val_rel_span[0]
                                v_end = q_start + val_rel_span[1]
                                value_boxes = _merge_word_boxes_by_line(
                                    words[v_start : v_end + 1]
                                )
                                _draw_boxes(
                                    draw,
                                    value_boxes,
                                    scale=scale,
                                    fill=VALUE_FILL_RGBA,
                                    outline=VALUE_OUTLINE_RGBA,
                                )

                composited = Image.alpha_composite(base_img, overlay).convert("RGB")
                buffer = io.BytesIO()
                composited.save(buffer, format="PNG", optimize=True)
                encoded_png = base64.b64encode(buffer.getvalue()).decode("ascii")

                pages_payload.append(
                    {
                        "page": page_no,
                        "width": composited.width,
                        "height": composited.height,
                        "matched_fields": matched_fields,
                        "image_base64": encoded_png,
                    }
                )
        finally:
            pdfium_doc.close()

    return {
        "file_type": "pdf",
        "total_pages": len(pages_payload),
        "pages": pages_payload,
    }


def _highlight_chunk_text_html(
    chunk_text: str,
    chunk_id: int | None,
    candidates: Sequence[dict[str, Any]],
) -> tuple[str, list[str]]:
    """Chèn <mark> 2 màu cho Quote và Value trên một chunk văn bản, chống lồng thẻ HTML."""
    matches = list(_NON_WHITESPACE_RE.finditer(chunk_text))
    if not matches:
        return html.escape(chunk_text), []

    token_strings = [m.group(0) for m in matches]
    # Mảng vai trò theo từng ký tự: 0 = thường, 1 = quote (vàng), 2 = value (xanh ưu tiên cao hơn)
    char_roles = [0] * len(chunk_text)
    matched_fields: list[str] = []

    for field in candidates:
        field_chunk_id = field.get("chunk_id")
        # Nếu đã biết chunk_id thì ưu tiên đúng chunk đó; trường hợp chunk_id=None vẫn thử tìm
        if field_chunk_id is not None and chunk_id is not None and int(field_chunk_id) != int(chunk_id):
            continue

        quote = str(field.get("quote") or "").strip()
        quote_span = find_token_span(token_strings, quote, min_score=75.0)
        if quote_span is None:
            continue

        field_name = str(field.get("name") or "")
        if field_name and field_name not in matched_fields:
            matched_fields.append(field_name)

        q_start, q_end = quote_span
        q_char_start = matches[q_start].start()
        q_char_end = matches[q_end].end()
        for pos in range(q_char_start, q_char_end):
            if char_roles[pos] < 1:
                char_roles[pos] = 1

        raw_value = field.get("value")
        if raw_value is not None and str(raw_value).strip():
            sub_tokens = token_strings[q_start : q_end + 1]
            val_rel_span = find_token_span(sub_tokens, str(raw_value), min_score=70.0)
            if val_rel_span is not None:
                v_start = q_start + val_rel_span[0]
                v_end = q_start + val_rel_span[1]
                v_char_start = matches[v_start].start()
                v_char_end = matches[v_end].end()
                for pos in range(v_char_start, v_char_end):
                    char_roles[pos] = 2

    # Ghép các đoạn cùng vai trò thành HTML an toàn đã escape
    parts: list[str] = []
    idx = 0
    total = len(chunk_text)
    while idx < total:
        role = char_roles[idx]
        end_idx = idx + 1
        while end_idx < total and char_roles[end_idx] == role:
            end_idx += 1
        segment = html.escape(chunk_text[idx:end_idx])
        if role == 2:
            parts.append(f'<mark data-hl="value" style="{VALUE_MARK_STYLE}">{segment}</mark>')
        elif role == 1:
            parts.append(f'<mark data-hl="quote" style="{QUOTE_MARK_STYLE}">{segment}</mark>')
        else:
            parts.append(segment)
        idx = end_idx

    return "".join(parts), matched_fields


def render_docx_preview(
    file_path: str | Path,
    fields: Sequence[dict[str, Any]],
    *,
    selected_field: str | None = None,
) -> dict[str, Any]:
    """Kết xuất toàn bộ tài liệu DOCX thành HTML giữ nguyên bảng biểu kèm tô sáng Quote và Value."""
    path = Path(file_path)
    if not path.is_file():
        raise FileNotFoundError(path)

    chunks = parse_document(path)
    candidates = _filter_candidate_fields(fields, selected_field=selected_field)
    all_matched: list[str] = []
    blocks_html: list[str] = []

    for chunk in chunks:
        chunk_id = chunk.get("chunk_id")
        text = str(chunk.get("text") or "")
        block_type = str(chunk.get("block_type") or "paragraph")

        highlighted, matched = _highlight_chunk_text_html(
            text,
            int(chunk_id) if chunk_id is not None else None,
            candidates,
        )
        for name in matched:
            if name not in all_matched:
                all_matched.append(name)

        if block_type == "heading":
            blocks_html.append(
                '<div style="font-weight: 700; font-size: 1.02rem; margin: 12px 0 6px 0; '
                f'color: #111827;">{highlighted}</div>'
            )
        elif block_type == "table_row":
            cells = [cell.strip() for cell in highlighted.split("|")]
            cells_html = "".join(
                '<td style="border: 1px solid #d1d5db; padding: 6px 10px; vertical-align: top;">'
                f"{cell}</td>"
                for cell in cells
            )
            blocks_html.append(
                '<table style="width: 100%; border-collapse: collapse; margin: 3px 0; '
                f'background-color: #f8fafc; font-size: 0.92rem;"><tr>{cells_html}</tr></table>'
            )
        else:
            blocks_html.append(
                f'<p style="margin: 5px 0; line-height: 1.6; color: #1f2937;">{highlighted}</p>'
            )

    full_html = (
        '<div style="font-family: system-ui, -apple-system, Segoe UI, sans-serif; '
        'background: #ffffff; padding: 20px 24px; border-radius: 8px; '
        'border: 1px solid #e5e7eb; font-size: 0.95rem;">'
        + "".join(blocks_html)
        + "</div>"
    )

    return {
        "file_type": "docx",
        "total_pages": 1,
        "pages": [
            {
                "page": 1,
                "matched_fields": all_matched,
                "html": full_html,
            }
        ],
    }


def build_document_preview(
    file_path: str | Path,
    fields: Sequence[dict[str, Any]],
    *,
    selected_field: str | None = None,
) -> dict[str, Any]:
    """Điều phối kết xuất bản xem trước đầy đủ kèm highlight theo định dạng tệp."""
    path = Path(file_path)
    suffix = path.suffix.lower()
    if suffix == ".pdf":
        return render_pdf_preview(path, fields, selected_field=selected_field)
    if suffix == ".docx":
        return render_docx_preview(path, fields, selected_field=selected_field)
    raise ValueError(f"Định dạng không hỗ trợ xem trước: {suffix or '(không có)'}")
