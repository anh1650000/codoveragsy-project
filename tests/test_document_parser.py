from pathlib import Path

import pytest

from app.parsing.document_parser import parse_document


ROOT = Path(__file__).resolve().parents[1]


def test_parse_pdf_returns_ordered_page_chunks_with_vietnamese_text():
    chunks = parse_document(ROOT / "data" / "contracts" / "hd_001.pdf")

    assert chunks
    assert [chunk["chunk_id"] for chunk in chunks] == list(range(len(chunks)))
    assert all(isinstance(chunk["page"], int) and chunk["page"] >= 1 for chunk in chunks)
    assert all(chunk["text"].strip() for chunk in chunks)
    assert any("An Phát" in chunk["text"] for chunk in chunks)


def test_parse_docx_uses_paragraphs_and_has_no_page_number():
    chunks = parse_document(ROOT / "data" / "contracts" / "hd_002.docx")

    assert chunks
    assert [chunk["chunk_id"] for chunk in chunks] == list(range(len(chunks)))
    assert all(chunk["page"] is None for chunk in chunks)
    assert all(chunk["text"].strip() for chunk in chunks)
    assert any("Bình Minh" in chunk["text"] for chunk in chunks)


def test_parse_document_rejects_unsupported_extension(tmp_path):
    unsupported = tmp_path / "contract.txt"
    unsupported.write_text("text", encoding="utf-8")

    with pytest.raises(ValueError, match="không được hỗ trợ"):
        parse_document(unsupported)


def test_parse_document_raises_file_not_found():
    with pytest.raises(FileNotFoundError):
        parse_document(ROOT / "data" / "contracts" / "non_existent_file.pdf")


def test_parse_empty_docx_raises_value_error(tmp_path):
    from docx import Document

    empty_docx = tmp_path / "empty.docx"
    doc = Document()
    doc.save(empty_docx)

    with pytest.raises(ValueError, match="không có đoạn văn bản đọc được"):
        parse_document(empty_docx)


def test_parse_docx_extracts_tables_in_body_order_with_block_types(tmp_path):
    from docx import Document

    docx_path = tmp_path / "with_table.docx"
    doc = Document()
    doc.add_heading("HỢP ĐỒNG DỊCH VỤ", level=1)
    doc.add_paragraph("Thông tin các bên:")
    table = doc.add_table(rows=2, cols=2)
    table.cell(0, 0).text = "Bên B"
    table.cell(0, 1).text = "Công ty TNHH An Phát"
    table.cell(1, 0).text = "Mã số thuế"
    table.cell(1, 1).text = "0310000001"
    doc.add_paragraph("Điều khoản cuối cùng.")
    doc.save(docx_path)

    chunks = parse_document(docx_path)
    assert [c["block_type"] for c in chunks] == [
        "heading",
        "paragraph",
        "table_row",
        "table_row",
        "paragraph",
    ]
    assert chunks[2]["text"] == "Bên B | Công ty TNHH An Phát"
    assert chunks[3]["text"] == "Mã số thuế | 0310000001"

    # Kiểm tra thực tế các hợp đồng DOCX dài có bảng đều đọc được table_row.
    real_009 = parse_document(ROOT / "data" / "contracts" / "contract_009.docx")
    assert any(c.get("block_type") == "table_row" for c in real_009)


def test_parse_pdf_strips_repeated_headers_footers_on_multipage(tmp_path):
    from reportlab.pdfgen import canvas

    pdf_path = tmp_path / "multipage.pdf"
    c = canvas.Canvas(str(pdf_path))
    for page_idx in range(1, 5):
        c.drawString(50, 800, "CONG TY ABC - HOP DONG MAU")
        c.drawString(50, 720, f"Noi dung dieu khoan trang {page_idx}.")
        c.drawString(50, 40, f"Trang {page_idx}/4")
        c.showPage()
    c.save()

    chunks = parse_document(pdf_path)
    texts = [ch["text"] for ch in chunks]
    assert len(texts) == 4
    assert all("CONG TY ABC" not in t for t in texts)
    assert all("Trang " not in t for t in texts)
    assert [ch["page"] for ch in chunks] == [1, 2, 3, 4]

