"""Các hàm thuần xử lý cấu hình, định dạng nhãn/màu và dữ liệu hiển thị cho Streamlit UI."""

import html
import os
import re
from collections.abc import Sequence

DEFAULT_API_BASE_URL = "http://localhost:8000"
DEFAULT_POLL_INTERVAL_SECONDS = 1.0
DEFAULT_POLL_TIMEOUT_SECONDS = 600.0

FIELD_LABELS: dict[str, str] = {
    "party_a_name": "Tên Bên A",
    "party_b_name": "Tên Bên B (Đối tác)",
    "party_b_tax_code": "Mã số thuế Bên B",
    "party_b_legal_representative": "Người đại diện Bên B",
    "contract_value": "Giá trị hợp đồng",
    "effective_date": "Ngày hiệu lực",
    "payment_terms": "Điều khoản thanh toán",
}

OVERALL_RESULT_META: dict[str, dict[str, str]] = {
    "CLEAN": {
        "label": "CLEAN — Hợp lệ",
        "severity": "success",
        "description": "Các trường kiểm chứng đạt yêu cầu và khớp với dữ liệu đối tác trong hệ thống.",
    },
    "NEEDS_REVIEW": {
        "label": "NEEDS_REVIEW — Cần kiểm tra thủ công",
        "severity": "warning",
        "description": "Có trường bắt buộc bị thiếu hoặc chưa đạt kiểm chứng trích dẫn sau số lượt retry tối đa.",
    },
    "DISCREPANCY_FOUND": {
        "label": "DISCREPANCY_FOUND — Phát hiện sai lệch",
        "severity": "error",
        "description": "Phát hiện sai lệch thông tin đối tác hoặc vượt hạn mức hợp đồng khi đối soát.",
    },
}

FIELD_STATUS_META: dict[str, dict[str, str]] = {
    "VERIFIED": {
        "label": "VERIFIED (Đã xác minh)",
        "color": "green",
        "css": "background-color: #dcfce7; color: #166534; font-weight: 600;",
    },
    "QUOTE_NOT_FOUND": {
        "label": "QUOTE_NOT_FOUND (Không thấy trích dẫn)",
        "color": "red",
        "css": "background-color: #fee2e2; color: #991b1b; font-weight: 600;",
    },
    "VALUE_NOT_IN_QUOTE": {
        "label": "VALUE_NOT_IN_QUOTE (Giá trị không khớp trích dẫn)",
        "color": "red",
        "css": "background-color: #fee2e2; color: #991b1b; font-weight: 600;",
    },
    "NOT_PRESENT": {
        "label": "NOT_PRESENT (Không có trong tài liệu)",
        "color": "gray",
        "css": "background-color: #f3f4f6; color: #374151; font-weight: 500;",
    },
}

AUDIT_ERROR_LABELS: dict[str, str] = {
    "ENTITY_NOT_FOUND": "ENTITY_NOT_FOUND (Không tìm thấy đối tác)",
    "IDENTITY_MISMATCH": "IDENTITY_MISMATCH (Sai lệch định danh)",
    "VALUE_OVER_LIMIT": "VALUE_OVER_LIMIT (Vượt hạn mức hợp đồng)",
    "NEEDS_HUMAN_REVIEW": "NEEDS_HUMAN_REVIEW (Cần người kiểm tra)",
    "INTERNAL_CONFLICT": "INTERNAL_CONFLICT (Mâu thuẫn nội tại trong tài liệu)",
}


def get_api_base_url() -> str:
    """Đọc địa chỉ API từ biến môi trường API_BASE_URL."""
    raw = os.getenv("API_BASE_URL", DEFAULT_API_BASE_URL).strip()
    return raw.rstrip("/") if raw else DEFAULT_API_BASE_URL


def get_poll_config() -> tuple[float, float]:
    """Đọc khoảng nghỉ và ngưỡng timeout (giây) cho polling từ biến môi trường."""
    interval_raw = os.getenv("UI_POLL_INTERVAL_SECONDS", str(DEFAULT_POLL_INTERVAL_SECONDS))
    timeout_raw = os.getenv("UI_POLL_TIMEOUT_SECONDS", str(DEFAULT_POLL_TIMEOUT_SECONDS))
    try:
        interval = max(0.5, float(interval_raw))
    except ValueError:
        interval = DEFAULT_POLL_INTERVAL_SECONDS
    try:
        timeout = max(5.0, float(timeout_raw))
    except ValueError:
        timeout = DEFAULT_POLL_TIMEOUT_SECONDS
    return interval, timeout


def format_overall_result(overall_result: str | None) -> dict[str, str]:
    """Ánh xạ overall_result sang nhãn, mức độ cảnh báo và mô tả."""
    if not overall_result:
        return {
            "label": "CHƯA CÓ KẾT QUẢ",
            "severity": "info",
            "description": "Chưa có kết luận tổng thể từ hệ thống.",
        }
    return OVERALL_RESULT_META.get(
        overall_result,
        {
            "label": overall_result,
            "severity": "info",
            "description": "Trạng thái tổng thể từ API.",
        },
    )


def map_field_status(status: str | None) -> dict[str, str]:
    """Ánh xạ trạng thái field sang nhãn chữ đầy đủ, màu và style CSS."""
    if not status:
        return {
            "label": "UNKNOWN (Không xác định)",
            "color": "gray",
            "css": "background-color: #f3f4f6; color: #374151;",
        }
    return FIELD_STATUS_META.get(
        status,
        {
            "label": status,
            "color": "gray",
            "css": "background-color: #f3f4f6; color: #374151;",
        },
    )


def get_status_cell_css(status_label: object) -> str:
    """Trả về CSS tô màu ô dựa trên mã trạng thái nằm trong chuỗi nhãn."""
    text = str(status_label or "")
    for status_code, meta in FIELD_STATUS_META.items():
        if text.startswith(status_code):
            return meta["css"]
    return ""


def format_field_name(name: str) -> str:
    """Chuyển tên biến field sang nhãn tiếng Việt dễ đọc kèm tên gốc."""
    vi_label = FIELD_LABELS.get(name)
    if vi_label:
        return f"{vi_label} ({name})"
    return name


def format_value(value: object) -> str:
    """Định dạng giá trị hiển thị; giữ rõ ràng khi None hoặc rỗng."""
    if value is None:
        return "(Không có)"
    text = str(value).strip()
    return text if text else "(Không có)"


def format_match_score(score: float | int | None) -> str:
    """Định dạng điểm khớp quote theo phần trăm."""
    if score is None:
        return "-"
    return f"{float(score):.1f}%"


def format_location(page: int | None, chunk_id: int | None) -> str:
    """Hiển thị vị trí nguồn dựa trên số trang (PDF) và chunk_id."""
    parts: list[str] = []
    if page is not None:
        parts.append(f"Trang {page}")
    if chunk_id is not None:
        parts.append(f"Đoạn #{chunk_id}")
    return " | ".join(parts) if parts else "-"


def format_token_span(token_start: int | None, token_end: int | None) -> str:
    """Định dạng khoảng lexical token 0-based nửa mở [token_start, token_end)."""
    if token_start is None or token_end is None:
        return "-"
    return f"tokens [{token_start}, {token_end})"


def _find_value_span_in_text(text: str, value: str | None) -> tuple[int, int] | None:
    """Tìm vị trí [start, end) của value trong đoạn match bằng pure stdlib (hỗ trợ cả chữ số)."""
    if not value:
        return None
    val_clean = str(value).strip()
    if not val_clean:
        return None

    idx = text.lower().find(val_clean.lower())
    if idx != -1:
        return idx, idx + len(val_clean)

    # Thử so chuỗi chữ số liên tiếp (vd value="0310000001" hoặc "500000000" trong "500.000.000")
    val_digits = re.sub(r"\D", "", val_clean)
    if len(val_digits) >= 4:
        digit_indices: list[int] = [i for i, ch in enumerate(text) if ch.isdigit()]
        text_digits = "".join(text[i] for i in digit_indices)
        d_pos = text_digits.find(val_digits)
        if d_pos != -1:
            return digit_indices[d_pos], digit_indices[d_pos + len(val_digits) - 1] + 1
    return None


def render_highlighted_evidence_html(
    evidence_context: dict | None,
    value: str | None = None,
) -> str:
    """Tạo đoạn HTML an toàn (đã escape) tô sáng Quote (vàng) và Value (xanh) trong ngữ cảnh."""
    if not evidence_context or not isinstance(evidence_context, dict):
        return ""
    before = html.escape(str(evidence_context.get("before") or ""))
    raw_match = str(evidence_context.get("match") or "")
    after = html.escape(str(evidence_context.get("after") or ""))
    if not raw_match:
        return ""

    quote_style = (
        "background-color: #fef08a; border-bottom: 2px solid #d97706; "
        "padding: 2px 4px; border-radius: 3px;"
    )
    value_style = (
        "background-color: #86efac; border-bottom: 2px solid #059669; "
        "padding: 2px 4px; border-radius: 3px; font-weight: 700; color: #064e3b;"
    )

    val_span = _find_value_span_in_text(raw_match, value)
    if val_span is None:
        match_html = f'<mark style="{quote_style}">{html.escape(raw_match)}</mark>'
    else:
        v_start, v_end = val_span
        q_head = html.escape(raw_match[:v_start])
        v_part = html.escape(raw_match[v_start:v_end])
        q_tail = html.escape(raw_match[v_end:])
        pieces: list[str] = []
        if q_head:
            pieces.append(f'<mark style="{quote_style}">{q_head}</mark>')
        pieces.append(f'<mark style="{value_style}">{v_part}</mark>')
        if q_tail:
            pieces.append(f'<mark style="{quote_style}">{q_tail}</mark>')
        match_html = "".join(pieces)

    return (
        "<div style=\"padding: 10px 12px; border-radius: 6px; border: 1px solid #e5e7eb; "
        "background-color: #f9fafb; font-size: 0.92rem; line-height: 1.55;\">"
        f"{before}{match_html}{after}"
        "</div>"
    )


# Danh sách công đoạn chuẩn của pipeline theo thứ tự thực thi để hiển thị tiến trình trực tiếp
PIPELINE_STAGES: tuple[tuple[str, str, str], ...] = (
    ("parse_node", "1. Đọc & phân tích cấu trúc tài liệu", "Tách đoạn văn bản, bảng biểu PDF/DOCX và lọc tiêu đề lặp"),
    ("route_context_node", "2. Lọc ngữ cảnh thông minh (BM25)", "Chọn lọc đúng các đoạn chứa thông tin các bên & điều khoản"),
    ("party_extraction_node", "3. AI trích xuất thông tin các bên", "Đọc Tên Bên A/B, Mã số thuế và Người đại diện kèm trích dẫn"),
    ("contract_terms_extraction_node", "4. AI trích xuất điều khoản chính", "Đọc Giá trị hợp đồng, Ngày hiệu lực và Điều khoản thanh toán"),
    ("merge_extractions_node", "5. Hợp nhất kết quả trích xuất", "Ghép nối đầu ra hai tác vụ đúng phạm vi phụ trách"),
    ("verify_citation_node", "6. Kiểm chứng bằng chứng (Code thuần)", "Đối chiếu nguyên văn trích dẫn, chống cắt cụt và tính vị trí từ"),
    ("detect_conflicts_node", "7. Quét mâu thuẫn nội tại", "Kiểm tra chéo nhiều điều khoản xem có giá trị tự mâu thuẫn"),
    ("reconcile_db_node", "8. Đối soát cơ sở dữ liệu PostgreSQL", "Kiểm tra đối tác, người đại diện và hạn mức hợp đồng"),
    ("generate_report_node", "9. Tổng hợp báo cáo & lưu kết quả", "Hoàn thiện cảnh báo và kết luận tổng thể"),
)

_RETRY_STAGE_LABELS: dict[str, tuple[str, str]] = {
    "extract_node": ("2. AI trích xuất toàn bộ trường", "Trích xuất thông tin kèm đoạn văn nguyên văn"),
    "targeted_retry_node": ("↻ Hỏi lại AI đúng trường chưa khớp", "Yêu cầu trích xuất lại chỉ những trường bị lỗi bằng chứng"),
    "retry_extraction_node": ("↻ Thử lại trích xuất lỗi", "Yêu cầu LLM sửa lại các trường chưa khớp trích dẫn"),
}


def build_live_progress_state(
    trace_log: Sequence[dict] | None,
    elapsed: float,
) -> dict:
    """Tính toán trạng thái từng bước và phần trăm tiến độ thực tế từ trace_log đang stream."""
    entries = list(trace_log or [])
    latest_by_node: dict[str, dict] = {}
    uses_single_agent = False
    retry_entries: list[dict] = []

    for entry in entries:
        node = str(entry.get("node") or "")
        if not node:
            continue
        latest_by_node[node] = entry
        if node == "extract_node":
            uses_single_agent = True
        if node in {"targeted_retry_node", "retry_extraction_node"}:
            retry_entries.append(entry)

    if uses_single_agent:
        ordered_stages = [
            PIPELINE_STAGES[0],
            ("extract_node", *_RETRY_STAGE_LABELS["extract_node"]),
            *PIPELINE_STAGES[5:],
        ]
    else:
        ordered_stages = list(PIPELINE_STAGES)

    # Tìm chỉ số công đoạn hoàn thành xa nhất trong danh sách chuẩn
    stage_keys = [s[0] for s in ordered_stages]
    last_done_idx = -1
    for idx, key in enumerate(stage_keys):
        if key in latest_by_node:
            last_done_idx = idx

    # Nếu node mới nhất là retry thì bước đang chạy kế tiếp là kiểm chứng lại trích dẫn
    last_node = str(entries[-1].get("node") or "") if entries else ""
    if last_node in {"targeted_retry_node", "retry_extraction_node"}:
        active_idx = stage_keys.index("verify_citation_node") if "verify_citation_node" in stage_keys else min(last_done_idx + 1, len(ordered_stages) - 1)
    elif last_done_idx >= len(ordered_stages) - 1:
        active_idx = -1
    else:
        active_idx = last_done_idx + 1

    steps: list[dict[str, str]] = []
    done_count = 0
    for idx, (key, title, default_desc) in enumerate(ordered_stages):
        if idx <= last_done_idx and idx != active_idx:
            step_status = "done"
            done_count += 1
            summary = str(latest_by_node.get(key, {}).get("summary") or default_desc)
        elif idx == active_idx:
            step_status = "active"
            summary = default_desc
        else:
            step_status = "pending"
            summary = default_desc
        steps.append(
            {
                "node": key,
                "label": title,
                "status": step_status,
                "summary": summary,
            }
        )

    total_steps = max(len(ordered_stages), 1)
    if last_done_idx >= len(ordered_stages) - 1 and active_idx == -1:
        progress = 1.0
        current_title = "Hoàn tất thẩm định hợp đồng"
    else:
        # Cho thanh tiến độ nhích nhẹ theo thời gian trong giới hạn bước đang chạy để tạo phản hồi mượt
        base_ratio = done_count / total_steps
        in_step_hint = min(0.07, (elapsed % 12.0) / 170.0)
        progress = min(0.96, max(0.06, base_ratio + in_step_hint))
        current_title = ordered_stages[active_idx][1] if 0 <= active_idx < total_steps else ordered_stages[0][1]

    return {
        "progress": progress,
        "current_stage_title": current_title,
        "completed_count": done_count,
        "total_count": total_steps,
        "retry_count": len(retry_entries),
        "last_retry_summary": str(retry_entries[-1].get("summary") or "") if retry_entries else "",
        "steps": steps,
    }


def render_live_progress_html(progress_state: dict, elapsed: float) -> str:
    """Tạo bảng hiển thị tiến trình thời gian thực có hiệu ứng hoạt động cho màn hình chờ."""
    current_title = html.escape(str(progress_state.get("current_stage_title") or "Đang xử lý..."))
    elapsed_text = html.escape(format_elapsed(elapsed))
    done_cnt = int(progress_state.get("completed_count") or 0)
    total_cnt = int(progress_state.get("total_count") or 1)
    retry_count = int(progress_state.get("retry_count") or 0)
    retry_summary = html.escape(str(progress_state.get("last_retry_summary") or ""))

    rows_html: list[str] = []
    for step in progress_state.get("steps", []):
        status = step.get("status", "pending")
        label = html.escape(str(step.get("label") or ""))
        summary = html.escape(str(step.get("summary") or ""))

        if status == "done":
            icon_html = '<span style="color:#16a34a; font-weight:700; width:20px; display:inline-block;">&#10004;</span>'
            row_style = "color:#1f2937; background:#f0fdf4; border-left:3px solid #16a34a;"
            badge = '<span style="font-size:0.75rem; color:#15803d; font-weight:600;">Xong</span>'
        elif status == "active":
            icon_html = '<span class="cg-pulse-dot"></span>'
            row_style = "color:#1e3a8a; background:#eff6ff; border-left:3px solid #2563eb; font-weight:600;"
            badge = '<span style="font-size:0.75rem; color:#1d4ed8; font-weight:700;">Đang chạy...</span>'
        else:
            icon_html = '<span style="color:#9ca3af; width:20px; display:inline-block;">&#9675;</span>'
            row_style = "color:#6b7280; background:#f9fafb; border-left:3px solid #d1d5db;"
            badge = '<span style="font-size:0.75rem; color:#9ca3af;">Chờ</span>'

        rows_html.append(
            f'<div style="display:flex; justify-content:space-between; align-items:flex-start; '
            f'gap:10px; padding:7px 10px; margin-bottom:5px; border-radius:6px; {row_style}">'
            f'<div style="display:flex; align-items:flex-start; gap:8px;">'
            f'{icon_html}'
            f'<div><div style="font-size:0.88rem;">{label}</div>'
            f'<div style="font-size:0.78rem; opacity:0.85; margin-top:1px;">{summary}</div></div>'
            f'</div>'
            f'<div style="white-space:nowrap;">{badge}</div>'
            f'</div>'
        )

    retry_banner = ""
    if retry_count > 0:
        retry_banner = (
            f'<div style="margin:6px 0 8px 0; padding:6px 10px; border-radius:6px; '
            f'background:#fffbeb; border:1px solid #fcd34d; color:#92400e; font-size:0.82rem;">'
            f'<b>Thử lại có mục tiêu (lần {retry_count}):</b> {retry_summary}</div>'
        )

    return (
        "<style>"
        "@keyframes cg-pulse { 0%, 100% { transform: scale(0.95); opacity: 1; } "
        "50% { transform: scale(1.25); opacity: 0.45; } }"
        ".cg-pulse-dot { display:inline-block; width:10px; height:10px; margin:5px 5px 0 4px; "
        "border-radius:50%; background:#2563eb; animation: cg-pulse 1.1s infinite ease-in-out; }"
        "</style>"
        '<div style="border:1px solid #dbeafe; border-radius:10px; padding:12px 14px; background:#ffffff;">'
        '<div style="display:flex; justify-content:space-between; align-items:center; '
        'margin-bottom:10px; padding-bottom:8px; border-bottom:1px solid #e5e7eb;">'
        f'<div style="font-size:0.95rem; font-weight:700; color:#1d4ed8;">{current_title}</div>'
        f'<div style="font-size:0.84rem; font-weight:600; color:#374151; '
        f'background:#f3f4f6; padding:3px 9px; border-radius:999px;">'
        f'Bước {done_cnt}/{total_cnt} &bull; {elapsed_text}</div>'
        "</div>"
        f"{retry_banner}"
        f'{"".join(rows_html)}'
        "</div>"
    )


def format_elapsed(seconds: float) -> str:
    """Định dạng thời gian đã trôi qua gọn gàng (giây hoặc phút:giây)."""
    total = max(0, int(seconds))
    if total < 60:
        return f"{total}s"
    minutes, rem = divmod(total, 60)
    return f"{minutes}m {rem:02d}s"


def build_field_rows(fields: Sequence[dict]) -> list[dict[str, str]]:
    """Chuẩn bị danh sách dòng hiển thị bảng kết quả các trường trích xuất."""
    rows: list[dict[str, str]] = []
    for field in fields:
        name = str(field.get("name") or "")
        status = field.get("status")
        status_meta = map_field_status(str(status) if status is not None else None)
        rows.append(
            {
                "Trường": format_field_name(name),
                "Giá trị trích xuất": format_value(field.get("value")),
                "Trạng thái": status_meta["label"],
                "Điểm khớp": format_match_score(field.get("match_score")),
                "Vị trí": format_location(field.get("page"), field.get("chunk_id")),
            }
        )
    return rows


def format_audit_items(audit_items: Sequence[dict]) -> list[dict[str, str]]:
    """Chuẩn hóa danh sách cảnh báo audit_items để hiển thị rõ ràng trên UI."""
    formatted: list[dict[str, str]] = []
    for item in audit_items:
        error_type = str(item.get("error_type") or "")
        field_name = item.get("field_name")
        formatted.append(
            {
                "Loại cảnh báo": AUDIT_ERROR_LABELS.get(error_type, error_type or "-"),
                "Trường liên quan": format_field_name(str(field_name)) if field_name else "-",
                "Giá trị trong hợp đồng": format_value(item.get("extracted_value")),
                "Giá trị kỳ vọng": format_value(item.get("expected_value")),
                "Chi tiết": format_value(item.get("detail")),
            }
        )
    return formatted
