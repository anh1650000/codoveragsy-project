"""Giao diện Streamlit cho Hệ thống Thẩm định & Trích xuất Hợp đồng."""

import base64
import html
import sys
import time
from pathlib import Path

import pandas as pd
import streamlit as st

# Bảo đảm import được gói `ui.*` khi chạy `streamlit run ui/streamlit_app.py` từ bất kỳ thư mục nào
ROOT_DIR = Path(__file__).resolve().parents[1]
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from ui.api_client import (
    ApiClientError,
    check_api_health,
    fetch_audit_result,
    fetch_contract_preview,
    trigger_audit_process,
    upload_contract_file,
)
from ui.formatters import (
    build_field_rows,
    build_live_progress_state,
    format_audit_items,
    format_elapsed,
    format_field_name,
    format_location,
    format_match_score,
    format_overall_result,
    format_token_span,
    format_value,
    get_api_base_url,
    get_poll_config,
    get_status_cell_css,
    map_field_status,
    render_highlighted_evidence_html,
    render_live_progress_html,
)


def _init_session_state() -> None:
    """Khởi tạo các khóa trạng thái phiên để tránh mất dữ liệu khi Streamlit rerun."""
    defaults = {
        "contract_id": None,
        "file_name": None,
        "audit_result": None,
        "ui_error": None,
        "timed_out": False,
        "preview_cache": {},
    }
    for key, default_value in defaults.items():
        if key not in st.session_state:
            st.session_state[key] = default_value


def _poll_until_finished(
    api_base_url: str,
    contract_id: int,
    poll_interval: float,
    poll_timeout: float,
) -> None:
    """Theo dõi tiến độ từng bước thời gian thực cho tới khi DONE, FAILED hoặc timeout."""
    started_at = time.monotonic()
    st.session_state["timed_out"] = False
    st.session_state["ui_error"] = None

    with st.status(
        f"⚡ Đang khởi tạo quy trình thẩm định hợp đồng #{contract_id}...",
        expanded=True,
        state="running",
    ) as status_box:
        progress_bar = st.progress(0.06)
        live_panel = st.empty()

        initial_state = build_live_progress_state([], 0.0)
        live_panel.markdown(render_live_progress_html(initial_state, 0.0), unsafe_allow_html=True)

        while True:
            elapsed = time.monotonic() - started_at
            try:
                result = fetch_audit_result(api_base_url, contract_id, include_trace=True)
            except ApiClientError as error:
                st.session_state["ui_error"] = str(error)
                status_box.update(
                    label=f"Mất kết nối API khi theo dõi hợp đồng #{contract_id}",
                    state="error",
                    expanded=True,
                )
                return

            trace_log = result.get("trace_log") or []
            status = result.get("status")

            if status == "DONE":
                st.session_state["audit_result"] = result
                done_state = build_live_progress_state(trace_log, elapsed)
                done_state["progress"] = 1.0
                progress_bar.progress(1.0)
                live_panel.markdown(
                    render_live_progress_html(done_state, elapsed),
                    unsafe_allow_html=True,
                )
                status_box.update(
                    label=f"✅ Hoàn tất thẩm định hợp đồng #{contract_id} sau {format_elapsed(elapsed)}",
                    state="complete",
                    expanded=False,
                )
                return

            if status == "FAILED":
                st.session_state["audit_result"] = result
                err_msg = result.get("error_message") or "Quá trình xử lý thất bại không rõ nguyên nhân."
                st.session_state["ui_error"] = f"Xử lý hợp đồng #{contract_id} thất bại: {err_msg}"
                status_box.update(
                    label=f"Thất bại ở hợp đồng #{contract_id} sau {format_elapsed(elapsed)}",
                    state="error",
                    expanded=True,
                )
                return

            progress_state = build_live_progress_state(trace_log, elapsed)
            progress_bar.progress(float(progress_state["progress"]))
            live_panel.markdown(
                render_live_progress_html(progress_state, elapsed),
                unsafe_allow_html=True,
            )

            if elapsed >= poll_timeout:
                st.session_state["timed_out"] = True
                st.session_state["audit_result"] = result
                status_box.update(
                    label=f"Quá thời gian chờ ({format_elapsed(poll_timeout)}) cho hợp đồng #{contract_id}",
                    state="error",
                    expanded=True,
                )
                return

            status_box.update(
                label=f"⚡ {progress_state['current_stage_title']} ({format_elapsed(elapsed)})",
                state="running",
                expanded=True,
            )
            time.sleep(poll_interval)


def _render_overall_banner(
    overall_result: str | None,
    contract_id: int,
    file_name: str | None,
    retry_count: int,
) -> None:
    """Hiển thị kết luận tổng thể nổi bật kèm thông tin hợp đồng và số lần retry."""
    meta = format_overall_result(overall_result)
    headline = f"**Kết luận tổng thể:** {meta['label']}\n\n{meta['description']}"
    severity = meta["severity"]
    if severity == "success":
        st.success(headline)
    elif severity == "warning":
        st.warning(headline)
    elif severity == "error":
        st.error(headline)
    else:
        st.info(headline)

    col1, col2, col3 = st.columns(3)
    col1.metric("Mã hợp đồng (contract_id)", str(contract_id))
    col2.metric("Tên tệp", file_name or "-")
    col3.metric("Số lần retry trích dẫn", str(retry_count))


def _get_cached_preview(
    api_base_url: str,
    contract_id: int,
    field_name: str | None,
) -> dict:
    """Lấy bản xem trước từ cache phiên hoặc gọi API để tránh render lại khi thao tác UI."""
    cache: dict = st.session_state.setdefault("preview_cache", {})
    cache_key = (int(contract_id), field_name or "__ALL__")
    if cache_key not in cache:
        cache[cache_key] = fetch_contract_preview(
            api_base_url,
            contract_id,
            field_name=field_name,
        )
    return cache[cache_key]


def _render_document_viewer(
    api_base_url: str,
    contract_id: int,
    fields: list[dict],
) -> None:
    """Hiển thị toàn bộ tài liệu PDF/DOCX kèm tô sáng 2 màu (Quote màu vàng, Value màu xanh)."""
    st.markdown("### Tài liệu gốc & Highlight bằng chứng")

    legend_html = (
        '<div style="display:flex; flex-wrap:wrap; gap:12px; align-items:center; '
        'padding:8px 12px; margin-bottom:10px; border-radius:8px; '
        'background:#f8fafc; border:1px solid #e2e8f0; font-size:0.86rem;">'
        '<span style="font-weight:600; color:#334155;">Chú giải màu:</span>'
        '<span><mark style="background:#fef08a; border-bottom:2px solid #d97706; '
        'padding:1px 6px; border-radius:3px;">Đoạn trích dẫn nguồn (Quote)</mark></span>'
        '<span><mark style="background:#86efac; border-bottom:2px solid #059669; '
        'padding:1px 6px; border-radius:3px; font-weight:700; color:#064e3b;">Giá trị trích xuất (Value)</mark></span>'
        "</div>"
    )
    st.markdown(legend_html, unsafe_allow_html=True)

    # Bộ lọc chọn xem toàn bộ hay tập trung vào đúng 1 trường cụ thể
    highlightable = [f for f in fields if str(f.get("quote") or "").strip()]
    option_keys: list[str | None] = [None] + [str(f.get("name")) for f in highlightable]
    label_map: dict[str | None, str] = {None: "Tất cả các trường đã xác minh"}
    for f in highlightable:
        fname = str(f.get("name"))
        page_hint = f" (Trang {f['page']})" if f.get("page") else ""
        label_map[fname] = f"{format_field_name(fname)}{page_hint}"

    selected_field = st.selectbox(
        "Lọc highlight trên tài liệu:",
        options=option_keys,
        format_func=lambda k: label_map.get(k, str(k)),
        key=f"preview_filter_{contract_id}",
    )

    try:
        with st.spinner("Đang kết xuất tài liệu và tô sáng bằng chứng..."):
            preview = _get_cached_preview(api_base_url, contract_id, selected_field)
    except ApiClientError as error:
        st.warning(f"Không thể hiển thị bản xem trước tài liệu: {error}")
        return

    file_type = preview.get("file_type")
    pages = preview.get("pages") or []
    total_pages = int(preview.get("total_pages") or len(pages))

    if not pages:
        st.info("Không có trang nội dung nào để hiển thị.")
        return

    if file_type == "pdf":
        matched_pages = [
            int(p["page"]) for p in pages if p.get("matched_fields")
        ]
        ctrl_col1, ctrl_col2 = st.columns([1.4, 1.0])
        view_mode = ctrl_col1.radio(
            "Chế độ xem PDF:",
            options=["Cuộn toàn bộ tài liệu", "Xem từng trang"],
            horizontal=True,
            key=f"pdf_mode_{contract_id}",
        )
        if matched_pages:
            ctrl_col2.caption(
                f"Tổng {total_pages} trang • Có highlight ở trang: {', '.join(map(str, matched_pages))}"
            )
        else:
            ctrl_col2.caption(f"Tổng {total_pages} trang")

        if view_mode == "Xem từng trang":
            default_page = matched_pages[0] if matched_pages else 1
            chosen_page = int(
                st.number_input(
                    "Chọn trang:",
                    min_value=1,
                    max_value=total_pages,
                    value=min(default_page, total_pages),
                    step=1,
                    key=f"pdf_page_{contract_id}_{selected_field or 'all'}",
                )
            )
            pages_to_show = [p for p in pages if int(p["page"]) == chosen_page]
        else:
            pages_to_show = pages

        with st.container(height=760, border=True):
            for page_item in pages_to_show:
                matched_names = page_item.get("matched_fields") or []
                if matched_names:
                    vn_names = ", ".join(format_field_name(n).split(" (")[0] for n in matched_names)
                    caption = f"Trang {page_item['page']} / {total_pages} — Highlight: {vn_names}"
                else:
                    caption = f"Trang {page_item['page']} / {total_pages}"

                img_bytes = base64.b64decode(page_item["image_base64"])
                st.image(img_bytes, caption=caption, width="stretch")

    elif file_type == "docx":
        page_item = pages[0]
        matched_names = page_item.get("matched_fields") or []
        if matched_names:
            vn_names = ", ".join(html.escape(format_field_name(n).split(" (")[0]) for n in matched_names)
            st.caption(f"Tài liệu Word đầy đủ — Đang tô sáng: {vn_names}")
        with st.container(height=760, border=True):
            st.markdown(page_item.get("html") or "", unsafe_allow_html=True)
    else:
        st.info("Định dạng bản xem trước chưa được hỗ trợ.")


def _render_results_section(result: dict, file_name: str | None, api_base_url: str) -> None:
    """Hiển thị bố cục 2 cột: bản chiếu tài liệu tô sáng 2 màu + kết quả thẩm định chi tiết."""
    contract_id = int(result.get("contract_id") or st.session_state.get("contract_id") or 0)
    retry_count = int(result.get("retry_count") or 0)

    st.divider()
    st.subheader("Kết quả thẩm định")

    _render_overall_banner(
        overall_result=result.get("overall_result"),
        contract_id=contract_id,
        file_name=file_name,
        retry_count=retry_count,
    )

    fields = result.get("fields") or []
    audit_items = result.get("audit_items") or []

    col_doc, col_audit = st.columns([1.2, 1.0], gap="large")

    with col_doc:
        _render_document_viewer(api_base_url, contract_id, fields)

    with col_audit:
        # 1. Bảng các trường trích xuất kèm trạng thái có nhãn chữ + tô màu
        st.markdown("### 1. Các trường trích xuất & kiểm chứng")
        if fields:
            rows = build_field_rows(fields)
            df = pd.DataFrame(rows)
            styled_df = df.style.map(get_status_cell_css, subset=["Trạng thái"])
            st.dataframe(styled_df, width="stretch", hide_index=True)
        else:
            st.info("Chưa có dữ liệu trường trích xuất.")

        # 2. Danh sách cảnh báo đối soát và kiểm tra thủ công
        st.markdown("### 2. Cảnh báo đối soát & kiểm tra (audit_items)")
        if audit_items:
            audit_rows = format_audit_items(audit_items)
            st.dataframe(pd.DataFrame(audit_rows), width="stretch", hide_index=True)
        else:
            st.success("Không có cảnh báo sai lệch hoặc trường cần rà soát thủ công.")

        # 3. Xem chi tiết quote nguồn từng trường
        st.markdown("### 3. Chi tiết bằng chứng nguồn theo trường")
        for field in fields:
            name = str(field.get("name") or "")
            status_meta = map_field_status(field.get("status"))
            score_text = format_match_score(field.get("match_score"))
            header = f"{format_field_name(name)} — {status_meta['label']} ({score_text})"
            with st.expander(header, expanded=False):
                c1, c2 = st.columns(2)
                c1.write(f"**Giá trị:** {format_value(field.get('value'))}")
                c2.write(f"**Vị trí:** {format_location(field.get('page'), field.get('chunk_id'))}")
                c3, c4 = st.columns(2)
                c3.write(f"**Token offset:** {format_token_span(field.get('token_start'), field.get('token_end'))}")
                c4.write(f"**Điểm khớp:** {score_text}")

                highlighted_html = render_highlighted_evidence_html(
                    field.get("evidence_context"),
                    value=field.get("value"),
                )
                if highlighted_html:
                    st.write("**Ngữ cảnh nguồn (Quote vàng · Value xanh):**")
                    st.markdown(highlighted_html, unsafe_allow_html=True)
                st.write("**Đoạn trích nguyên văn (quote):**")
                quote = field.get("quote")
                if quote:
                    st.code(quote, language=None)
                else:
                    st.caption("Không có trích dẫn nguồn.")

    # 4. Nhật ký thực thi agent (trace_log)
    st.markdown("### 4. Nhật ký thực thi LangGraph (trace_log)")
    trace_log = result.get("trace_log") or []
    with st.expander(f"Xem trace_log ({len(trace_log)} bước)", expanded=False):
        if trace_log:
            trace_df = pd.DataFrame(
                [
                    {
                        "Node": entry.get("node", "-"),
                        "Thời điểm": entry.get("ts", "-"),
                        "Tóm tắt": entry.get("summary", "-"),
                        "Quyết định": entry.get("decision", "-"),
                    }
                    for entry in trace_log
                ]
            )
            st.dataframe(trace_df, width="stretch", hide_index=True)
        else:
            st.caption("Không có dữ liệu trace_log.")


def main() -> None:
    st.set_page_config(
        page_title="Contract Verification Agent",
        layout="wide",
    )
    _init_session_state()

    api_base_url = get_api_base_url()
    poll_interval, poll_timeout = get_poll_config()

    st.title("Thẩm định & Trích xuất Thông tin Hợp đồng")
    st.caption(
        "Tải lên hợp đồng PDF (có lớp chữ) hoặc DOCX để trích xuất thông tin kèm trích dẫn nguồn, "
        "kiểm chứng bằng code thuần, đối chiếu cơ sở dữ liệu và tô sáng trực tiếp trên bản chiếu tài liệu."
    )

    with st.sidebar:
        st.subheader("Kết nối hệ thống")
        st.text(f"API: {api_base_url}")
        st.text(f"Nhịp cập nhật: {poll_interval:.1f}s | Timeout: {int(poll_timeout)}s")
        if check_api_health(api_base_url):
            st.success("API đang hoạt động")
        else:
            st.error("API không phản hồi (/api/v1/healthz)")

    # Màn 1: Tải lên và kích hoạt xử lý
    st.subheader("Tải lên hợp đồng")
    uploaded_file = st.file_uploader(
        "Chọn tệp hợp đồng (.pdf hoặc .docx)",
        type=["pdf", "docx"],
        accept_multiple_files=False,
    )

    col_action, col_refresh = st.columns([2, 1])
    start_clicked = col_action.button(
        "Tải lên & Thẩm định",
        type="primary",
        disabled=uploaded_file is None,
    )
    refresh_clicked = col_refresh.button(
        "Kiểm tra lại kết quả",
        disabled=st.session_state.get("contract_id") is None,
    )

    if start_clicked and uploaded_file is not None:
        st.session_state["audit_result"] = None
        st.session_state["ui_error"] = None
        st.session_state["timed_out"] = False
        st.session_state["preview_cache"] = {}
        try:
            upload_resp = upload_contract_file(
                base_url=api_base_url,
                file_name=uploaded_file.name,
                content=uploaded_file.getvalue(),
                content_type=uploaded_file.type,
            )
            contract_id = int(upload_resp["contract_id"])
            st.session_state["contract_id"] = contract_id
            st.session_state["file_name"] = upload_resp.get("file_name") or uploaded_file.name

            trigger_audit_process(base_url=api_base_url, contract_id=contract_id)
            _poll_until_finished(api_base_url, contract_id, poll_interval, poll_timeout)
        except ApiClientError as error:
            st.session_state["ui_error"] = str(error)

    if refresh_clicked and st.session_state.get("contract_id") is not None:
        contract_id = int(st.session_state["contract_id"])
        st.session_state["ui_error"] = None
        try:
            latest = fetch_audit_result(api_base_url, contract_id, include_trace=True)
            st.session_state["audit_result"] = latest
            if latest.get("status") == "PROCESSING":
                _poll_until_finished(api_base_url, contract_id, poll_interval, poll_timeout)
            elif latest.get("status") == "FAILED":
                err_msg = latest.get("error_message") or "Xử lý thất bại."
                st.session_state["ui_error"] = f"Xử lý hợp đồng #{contract_id} thất bại: {err_msg}"
            else:
                st.session_state["timed_out"] = False
        except ApiClientError as error:
            st.session_state["ui_error"] = str(error)

    if st.session_state.get("ui_error"):
        st.error(st.session_state["ui_error"])

    if st.session_state.get("timed_out"):
        st.warning(
            f"Đã hết thời gian chờ ({format_elapsed(poll_timeout)}) nhưng backend có thể vẫn đang xử lý. "
            "Nhấn nút **Kiểm tra lại kết quả** để cập nhật mà không cần tải lại tệp."
        )

    result = st.session_state.get("audit_result")
    if result and result.get("status") == "DONE":
        _render_results_section(result, st.session_state.get("file_name"), api_base_url)


if __name__ == "__main__":
    main()
