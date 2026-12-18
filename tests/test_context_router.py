"""Unit test cho HybridContextRouter (BM25 + từ khóa nghiệp vụ + cửa sổ lân cận + ngân sách token)."""

from app.retrieval.context_router import (
    HybridContextRouter,
    compute_retrieval_recall,
    estimate_tokens,
)


def _build_long_contract_chunks(filler_count: int = 80) -> list[dict]:
    chunks = [
        {"chunk_id": 0, "page": 1, "text": "HỢP ĐỒNG CUNG CẤP DỊCH VỤ DÀI HẠN", "block_type": "heading"},
        {"chunk_id": 1, "page": 1, "text": "Hôm nay, ngày 15 tháng 05 năm 2026, các bên gồm:", "block_type": "paragraph"},
        {"chunk_id": 2, "page": 1, "text": "BÊN A: Công ty TNHH Giải pháp Mekong", "block_type": "paragraph"},
        {"chunk_id": 3, "page": 1, "text": "BÊN B: Công ty Cổ phần Bình Minh", "block_type": "paragraph"},
        {"chunk_id": 4, "page": 1, "text": "Mã số thuế: 0310000002", "block_type": "paragraph"},
        {"chunk_id": 5, "page": 1, "text": "Người đại diện: Trần Quốc Bảo", "block_type": "paragraph"},
    ]
    for i in range(filler_count):
        chunks.append(
            {
                "chunk_id": len(chunks),
                "page": 2 + (i // 10),
                "text": (
                    f"Điều {i + 3}. Quy định bảo mật, bảo hành kỹ thuật, bất khả kháng và xử lý sự cố "
                    f"hệ thống phần mềm ở mức độ ưu tiên số {i + 1} theo quy trình nội bộ."
                ),
                "block_type": "paragraph",
            }
        )
    annex_page = 2 + (filler_count // 10) + 1
    chunks.extend(
        [
            {"chunk_id": len(chunks), "page": annex_page, "text": "PHỤ LỤC 01: GIÁ TRỊ VÀ THANH TOÁN", "block_type": "heading"},
            {
                "chunk_id": len(chunks) + 1,
                "page": annex_page,
                "text": "Giá trị hợp đồng | 850.000.000 VNĐ (Tám trăm năm mươi triệu đồng).",
                "block_type": "table_row",
            },
            {
                "chunk_id": len(chunks) + 2,
                "page": annex_page,
                "text": "Điều khoản thanh toán | Bên A thanh toán 100% trong vòng 15 ngày kể từ ngày nghiệm thu.",
                "block_type": "table_row",
            },
        ]
    )
    return chunks


def test_context_router_routes_party_and_terms_within_token_budget():
    chunks = _build_long_contract_chunks(filler_count=100)
    router = HybridContextRouter(max_tokens=900, top_k=10, neighbor_window=1)

    party_ctx, terms_ctx = router.route_both(chunks)

    assert party_ctx.original_tokens > 900
    assert party_ctx.routed_tokens <= 900
    assert terms_ctx.routed_tokens <= 900
    assert party_ctx.reduction_pct > 50.0
    assert terms_ctx.reduction_pct > 50.0
    # Thứ tự chunk_id phải luôn tăng dần theo mạch đọc tài liệu.
    assert party_ctx.selected_chunk_ids == sorted(party_ctx.selected_chunk_ids)
    assert terms_ctx.selected_chunk_ids == sorted(terms_ctx.selected_chunk_ids)

    party_joined = " ".join(ch["text"] for ch in party_ctx.chunks)
    terms_joined = " ".join(ch["text"] for ch in terms_ctx.chunks)
    assert "0310000002" in party_joined
    assert "Trần Quốc Bảo" in party_joined
    assert "850.000.000 VNĐ" in terms_joined
    assert "15 ngày" in terms_joined
    assert "15 tháng 05 năm 2026" in terms_joined


def test_context_router_computes_retrieval_recall_and_combined_route():
    chunks = _build_long_contract_chunks(filler_count=80)
    router = HybridContextRouter(max_tokens=1200, top_k=12, neighbor_window=1)
    party_ctx, terms_ctx = router.route_both(chunks)
    combined = router.route_combined(chunks)

    gold_quotes = {
        "party_a_name": "BÊN A: Công ty TNHH Giải pháp Mekong",
        "party_b_name": "BÊN B: Công ty Cổ phần Bình Minh",
        "party_b_tax_code": "Mã số thuế: 0310000002",
        "party_b_legal_representative": "Người đại diện: Trần Quốc Bảo",
        "contract_value": "850.000.000 VNĐ (Tám trăm năm mươi triệu đồng).",
        "effective_date": "Hôm nay, ngày 15 tháng 05 năm 2026, các bên gồm:",
        "payment_terms": "Bên A thanh toán 100% trong vòng 15 ngày kể từ ngày nghiệm thu.",
    }
    hits, total, per_field = compute_retrieval_recall(
        chunks,
        party_ctx.selected_chunk_ids,
        terms_ctx.selected_chunk_ids,
        gold_quotes,
    )
    assert total == 7
    assert hits == 7, f"Thiếu trường khi truy hồi: {per_field}"
    assert combined.routed_tokens <= 1200
    assert estimate_tokens("Hợp đồng thử nghiệm") > 0


def test_party_router_keeps_individual_contract_party_blocks_and_cccd():
    """Hợp đồng dân sự cá nhân (Bên cho thuê / Bên thuê, Căn cước) phải giữ trọn khối Bên A và Bên B."""
    chunks = [
        {"chunk_id": 0, "page": 1, "text": "BÀI TẬP SOẠN THẢO HỢP ĐỒNG THUÊ ĐẤT", "block_type": "heading"},
        {"chunk_id": 1, "page": 1, "text": "Trang bìa tài liệu học tập", "block_type": "paragraph"},
        {"chunk_id": 2, "page": 2, "text": "Căn cứ Bộ luật Dân sự số 91/2015/QH13", "block_type": "paragraph"},
        {"chunk_id": 3, "page": 2, "text": "Căn cứ Luật Đất đai số 31/2024/QH15", "block_type": "paragraph"},
        {"chunk_id": 4, "page": 2, "text": "Chúng tôi gồm có:", "block_type": "paragraph"},
        {"chunk_id": 5, "page": 2, "text": "Bên cho thuê đất (sau đây gọi là bên A):", "block_type": "paragraph"},
        {"chunk_id": 6, "page": 2, "text": "Ông : LÊ VĂN SƠN", "block_type": "paragraph"},
        {"chunk_id": 7, "page": 2, "text": "Sinh năm : 1975", "block_type": "paragraph"},
        {"chunk_id": 8, "page": 2, "text": "Căn cước :123006780 cấp ngày 12/01/2021", "block_type": "paragraph"},
        {"chunk_id": 9, "page": 2, "text": "Nơi cư trú : xã Lý Văn Lâm, thành phố Cà Mau", "block_type": "paragraph"},
        {"chunk_id": 10, "page": 2, "text": "Bên thuê đất (sau đây gọi là bên B):", "block_type": "paragraph"},
        {"chunk_id": 11, "page": 2, "text": "Ông : PHAN XUÂN AN", "block_type": "paragraph"},
        {"chunk_id": 12, "page": 2, "text": "Sinh năm : 1980", "block_type": "paragraph"},
        {"chunk_id": 13, "page": 2, "text": "Căn cước : 987650001 cấp ngày 30/09/2022", "block_type": "paragraph"},
        {"chunk_id": 14, "page": 2, "text": "Nơi cư trú : phường 5, thành phố Cà Mau", "block_type": "paragraph"},
    ]
    for i in range(60):
        chunks.append(
            {
                "chunk_id": len(chunks),
                "page": 3 + (i // 15),
                "text": (
                    f"Điều {i + 1}. Bên A và Bên B cam kết thực hiện đúng nghĩa vụ bàn giao diện tích đất thuê "
                    f"và các thỏa thuận liên quan theo quy định số {i + 1}."
                ),
                "block_type": "paragraph",
            }
        )

    router = HybridContextRouter(max_tokens=1800, top_k=16, neighbor_window=1)
    party_ctx = router.route_for_group(chunks, "party")
    joined = "\n".join(ch["text"] for ch in party_ctx.chunks)

    assert "LÊ VĂN SƠN" in joined
    assert "PHAN XUÂN AN" in joined
    assert "987650001" in joined
    assert party_ctx.routed_tokens <= 1800


def test_party_router_survives_cover_pages_and_body_obligation_noise():
    """Tài liệu có nhiều trang bìa/mục lục + nhiều câu nghĩa vụ nhắc cả Bên A/Bên B vẫn phải giữ trọn khối khai báo."""
    chunks: list[dict] = []
    # 45 chunk trang bìa / mục lục ở đầu tài liệu (đẩy phần khai báo sang trang 4, ngoài early_window)
    for i in range(45):
        chunks.append(
            {
                "chunk_id": len(chunks),
                "page": 1 + (i // 15),
                "text": f"Mục lục bài tập tiểu luận môn học thương mại phần {i + 1} giới thiệu tổng quan.",
                "block_type": "paragraph",
            }
        )
    # Khối khai báo thực sự ở trang 4
    chunks.extend(
        [
            {"chunk_id": len(chunks), "page": 4, "text": "Bên A: CÔNG TY XUẤT KHẨU NÔNG SẢN MIỀN TÂY", "block_type": "paragraph"},
            {"chunk_id": len(chunks) + 1, "page": 4, "text": "Địa chỉ: Số 12 Đường 3/2, Cần Thơ", "block_type": "paragraph"},
            {"chunk_id": len(chunks) + 2, "page": 4, "text": "Đại diện ông(bà) : Dương Gia Linh.", "block_type": "paragraph"},
            {"chunk_id": len(chunks) + 3, "page": 4, "text": "Chức vụ : Giám đốc.", "block_type": "paragraph"},
            {"chunk_id": len(chunks) + 4, "page": 4, "text": "Mã số thuế : 0292793890.", "block_type": "paragraph"},
            {"chunk_id": len(chunks) + 5, "page": 4, "text": "Bên B: CÔNG TY TNHH VẬN TẢI HOÀNG MINH", "block_type": "paragraph"},
            {"chunk_id": len(chunks) + 6, "page": 4, "text": "Đại diện ông(bà) : Trần Vang Phủ.", "block_type": "table_row"},
            {"chunk_id": len(chunks) + 7, "page": 4, "text": "Mã số thuế : 0292798020.", "block_type": "table_row"},
        ]
    )
    # 60 câu điều khoản dài nhắc đồng thời cả Bên A, Bên B và mã số thuế
    for i in range(60):
        chunks.append(
            {
                "chunk_id": len(chunks),
                "page": 5 + (i // 10),
                "text": (
                    f"Điều {i + 3}. Bên A phải thông báo bằng văn bản cho Bên B khi thay đổi địa chỉ hoặc "
                    f"mã số thuế trước ít nhất 12 giờ để Bên B xuất hóa đơn GTGT cho Bên A theo thỏa thuận."
                ),
                "block_type": "paragraph",
            }
        )

    router = HybridContextRouter(max_tokens=1800, top_k=16, neighbor_window=1)
    party_ctx = router.route_for_group(chunks, "party")
    joined = "\n".join(ch["text"] for ch in party_ctx.chunks)

    assert "CÔNG TY XUẤT KHẨU NÔNG SẢN MIỀN TÂY" in joined
    assert "CÔNG TY TNHH VẬN TẢI HOÀNG MINH" in joined
    assert "Trần Vang Phủ" in joined
    assert "0292798020" in joined
    assert party_ctx.routed_tokens <= 1800


def test_terms_router_survives_oversized_insurance_glossary_and_preserves_subsignals():
    """Hợp đồng bảo hiểm/tài chính dài với nhiều đoạn quy tắc lớn không được đẩy mất dòng số tiền, ngày hiệu lực và định kỳ đóng phí."""
    chunks: list[dict] = [
        {"chunk_id": 0, "page": 1, "text": "HỢP ĐỒNG BẢO HIỂM NHÂN THỌ", "block_type": "heading"},
        {"chunk_id": 1, "page": 3, "text": "Ngày hiệu lực Hợp đồng : 31/08/2023", "block_type": "paragraph"},
        {"chunk_id": 2, "page": 3, "text": "- Định kỳ đóng phí : Hàng Năm", "block_type": "paragraph"},
        {"chunk_id": 3, "page": 3, "text": "- Tổng Phí bảo hiểm Hợp đồng (đồng) : 10.000.000", "block_type": "paragraph"},
        {"chunk_id": 4, "page": 4, "text": "Số tiền bảo hiểm (đồng): 300.000.000", "block_type": "paragraph"},
    ]
    # 45 đoạn định nghĩa dài lặp nhiều từ khóa 'thanh toán', 'giá trị', 'phí bảo hiểm' nhưng không chứa số tiền cụ thể
    long_boilerplate = (
        "Quy định chung về giá trị hoàn lại, giá trị tài khoản hợp đồng, điều khoản thanh toán quyền lợi "
        "bảo hiểm và phương thức thanh toán phí bảo hiểm theo điều kiện tiêu chuẩn của doanh nghiệp bảo hiểm "
        "áp dụng cho toàn bộ thời hạn bảo hiểm khi bên mua bảo hiểm thực hiện đầy đủ nghĩa vụ thông báo "
        "bằng văn bản và tuân thủ các điều khoản loại trừ chung trong quy tắc sản phẩm. "
    ) * 3
    for i in range(45):
        chunks.append(
            {
                "chunk_id": len(chunks),
                "page": 5 + (i // 3),
                "text": f"Mục {i + 1}. {long_boilerplate}",
                "block_type": "paragraph",
            }
        )

    router = HybridContextRouter(max_tokens=1800, top_k=16, neighbor_window=1)
    terms_ctx = router.route_for_group(chunks, "terms")
    joined = "\n".join(ch["text"] for ch in terms_ctx.chunks)

    assert "31/08/2023" in joined
    assert "Hàng Năm" in joined
    assert "10.000.000" in joined
    assert "300.000.000" in joined
    assert terms_ctx.routed_tokens <= 1800
