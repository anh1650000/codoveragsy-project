"""Kiểm thử module kết xuất bản xem trước tài liệu PDF/DOCX kèm highlight 2 màu và API /preview."""

import base64
import io
from pathlib import Path

from fastapi.testclient import TestClient

from app.main import app
from app.parsing.document_preview import (
    find_token_span,
    render_docx_preview,
    render_pdf_preview,
)


def test_find_token_span_exact_fuzzy_and_digits():
    tokens = ["Giá", "trị", "hợp", "đồng:", "500.000.000", "đồng", "VND"]
    assert find_token_span(tokens, "hợp đồng: 500.000.000") == (2, 4)
    # Khớp fallback chỉ chữ số khi value bỏ dấu phân cách nghìn
    assert find_token_span(tokens, "500000000") == (4, 4)
    assert find_token_span(tokens, "không tồn tại trong văn bản", min_score=85.0) is None


def test_render_pdf_preview_returns_valid_png_with_matched_fields():
    pdf_path = Path("data/contracts/hd_001.pdf")
    fields = [
        {
            "name": "party_b_tax_code",
            "value": "0310000001",
            "quote": "Mã số thuế: 0310000001.",
            "status": "VERIFIED",
            "page": 1,
        },
        {
            "name": "contract_value",
            "value": "500.000.000 đồng",
            "quote": "Giá trị hợp đồng: 500.000.000 đồng",
            "status": "VERIFIED",
            "page": 1,
        },
        {
            "name": "party_b_name",
            "value": "Sai quote",
            "quote": "Đoạn không tồn tại",
            "status": "QUOTE_NOT_FOUND",
            "page": 1,
        },
    ]

    preview = render_pdf_preview(pdf_path, fields, scale=1.0)
    assert preview["file_type"] == "pdf"
    assert preview["total_pages"] >= 1
    first_page = preview["pages"][0]
    assert first_page["page"] == 1
    assert "party_b_tax_code" in first_page["matched_fields"]
    assert "contract_value" in first_page["matched_fields"]
    # Trường bị QUOTE_NOT_FOUND không nằm trong danh sách highlight mặc định
    assert "party_b_name" not in first_page["matched_fields"]

    png_bytes = base64.b64decode(first_page["image_base64"])
    assert png_bytes[:8] == b"\x89PNG\r\n\x1a\n"

    # Kiểm tra lọc theo đúng 1 trường cụ thể
    filtered = render_pdf_preview(pdf_path, fields, selected_field="contract_value", scale=1.0)
    assert filtered["pages"][0]["matched_fields"] == ["contract_value"]


def test_render_docx_preview_highlights_quote_and_value_distinctly():
    docx_path = Path("data/contracts/hd_002.docx")
    fields = [
        {
            "name": "party_b_tax_code",
            "value": "0310000002",
            "quote": "Mã số thuế: 0310000002.",
            "status": "VERIFIED",
            "page": None,
            "chunk_id": None,
        },
        {
            "name": "contract_value",
            "value": "VND 500.000.000",
            "quote": "Giá trị hợp đồng: VND 500.000.000.",
            "status": "VERIFIED",
            "page": None,
            "chunk_id": None,
        },
    ]

    preview = render_docx_preview(docx_path, fields)
    assert preview["file_type"] == "docx"
    assert preview["total_pages"] == 1
    page = preview["pages"][0]
    assert "party_b_tax_code" in page["matched_fields"]
    assert "contract_value" in page["matched_fields"]
    rendered_html = page["html"]
    # Kiểm tra xuất hiện cả hai màu tô sáng tách biệt: quote (#fef08a) và value (#86efac)
    assert "#fef08a" in rendered_html
    assert "#86efac" in rendered_html


def test_api_contract_preview_endpoint_valid_and_404():
    client = TestClient(app)

    not_found = client.get("/api/v1/contracts/999999/preview")
    assert not_found.status_code == 404

    sample_pdf = Path("data/contracts/hd_001.pdf").read_bytes()
    upload_res = client.post(
        "/api/v1/contracts/upload",
        files={"file": ("hd_001.pdf", io.BytesIO(sample_pdf), "application/pdf")},
    )
    assert upload_res.status_code == 201
    contract_id = upload_res.json()["contract_id"]

    preview_res = client.get(f"/api/v1/contracts/{contract_id}/preview")
    assert preview_res.status_code == 200
    payload = preview_res.json()
    assert payload["file_type"] == "pdf"
    assert payload["total_pages"] >= 1
    assert len(payload["pages"]) == payload["total_pages"]
