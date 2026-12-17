"""Unit test cho CrossClauseConflictDetector (phát hiện mâu thuẫn nội tại & chống báo động giả)."""

from app.extraction.schema import FieldStatus, VerifiedField
from app.guardrails.conflict_detector import CrossClauseConflictDetector


def test_conflict_detector_catches_conflicting_contract_value():
    chunks = [
        {"chunk_id": 0, "page": 1, "text": "Khoản tạm dự toán ban đầu từng ghi 400.000.000 đồng."},
        {
            "chunk_id": 1,
            "page": 2,
            "text": "Giá trị hợp đồng chính thức tại Phụ lục 01: 1.150.000.000 VNĐ (Bằng chữ: 1 tỷ 150 triệu đồng).",
        },
    ]
    verified = [
        VerifiedField(
            name="contract_value",
            value="1.150.000.000 VNĐ",
            quote="Giá trị hợp đồng chính thức tại Phụ lục 01: 1.150.000.000 VNĐ",
            status=FieldStatus.VERIFIED,
            match_score=100.0,
            page=2,
            chunk_id=1,
        )
    ]

    items = CrossClauseConflictDetector().detect(chunks, verified)
    assert len(items) == 1
    assert items[0].error_type == "INTERNAL_CONFLICT"
    assert items[0].field_name == "contract_value"
    assert "400,000,000" in items[0].detail
    assert "1,150,000,000" in items[0].detail


def test_conflict_detector_catches_conflicting_party_b_tax_code_and_ignores_party_a():
    chunks = [
        {"chunk_id": 0, "page": 1, "text": "BÊN A: Công ty TNHH Giải pháp Mekong"},
        {"chunk_id": 1, "page": 1, "text": "Mã số thuế: 0300009999."},
        {"chunk_id": 2, "page": 1, "text": "BÊN B: Công ty Cổ phần Đại Việt"},
        {"chunk_id": 3, "page": 1, "text": "Mã số thuế đối tác: 0370000006."},
        {
            "chunk_id": 4,
            "page": 1,
            "text": "Hồ sơ nháp trước đây ghi mã tham chiếu nội bộ 0310000006, nhưng mã số thuế pháp lý kê khai là 0370000006.",
        },
    ]

    items = CrossClauseConflictDetector().detect(chunks, [])
    assert len(items) == 1
    assert items[0].error_type == "INTERNAL_CONFLICT"
    assert items[0].field_name == "party_b_tax_code"
    assert "0300009999" not in items[0].detail
    assert "0310000006" in items[0].detail
    assert "0370000006" in items[0].detail


def test_conflict_detector_catches_conflicting_effective_date():
    chunks = [
        {"chunk_id": 0, "page": 1, "text": "Hôm nay, ngày 01 tháng 03 năm 2026, hai bên ký kết hợp đồng."},
        {"chunk_id": 1, "page": 2, "text": "Hợp đồng có hiệu lực kể từ ngày 15/04/2026."},
    ]

    items = CrossClauseConflictDetector().detect(chunks, [])
    assert len(items) == 1
    assert items[0].error_type == "INTERNAL_CONFLICT"
    assert items[0].field_name == "effective_date"
    assert "2026-03-01" in items[0].detail
    assert "2026-04-15" in items[0].detail


def test_conflict_detector_no_false_positive_on_clean_contract_with_installments_and_gpkd():
    chunks = [
        {"chunk_id": 0, "page": 1, "text": "Hôm nay, ngày 01 tháng 03 năm 2026, các bên gồm:"},
        {"chunk_id": 1, "page": 1, "text": "BÊN A: Công ty TNHH Giải pháp Mekong"},
        {"chunk_id": 2, "page": 1, "text": "Mã số thuế: 0300009999. Giấy ĐKKD cấp ngày 10/05/2018."},
        {"chunk_id": 3, "page": 1, "text": "BÊN B: Công ty TNHH An Phát"},
        {"chunk_id": 4, "page": 1, "text": "Mã số thuế: 0310000001-001. Giấy ĐKKD cấp ngày 22/08/2020."},
        {"chunk_id": 5, "page": 2, "text": "Giá trị hợp đồng: 500.000.000 VNĐ (Bằng chữ: 500 triệu đồng)."},
        {"chunk_id": 6, "page": 2, "text": "Đợt 1 tạm ứng 200.000.000 đồng sau khi ký; đợt 2 thanh toán 300.000.000 đồng sau nghiệm thu."},
        {"chunk_id": 7, "page": 2, "text": "Ngày nghiệm thu dự kiến: 30/06/2026."},
    ]

    items = CrossClauseConflictDetector().detect(chunks, [])
    assert items == []
