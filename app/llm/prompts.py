"""Prompt trích xuất trường hợp đồng và trích dẫn nguyên văn."""

from collections.abc import Sequence

from app.extraction.schema import FieldStatus, VerifiedField

PARTY_FIELDS: tuple[str, ...] = (
    "party_a_name",
    "party_b_name",
    "party_b_tax_code",
    "party_b_legal_representative",
)
TERMS_FIELDS: tuple[str, ...] = (
    "contract_value",
    "effective_date",
    "payment_terms",
)


SYSTEM_PROMPT = """Bạn là trợ lý AI chuyên trích xuất thông tin hợp đồng kinh tế tiếng Việt.
Nhiệm vụ của bạn là đọc kỹ văn bản và chỉ trả về DUY NHẤT một JSON object hợp lệ, không có markdown (không dùng ```json) và không kèm lời giải thích nào khác.

JSON phải chứa đầy đủ 7 trường sau:
1. party_a_name: Tên đơn vị hoặc cá nhân Bên A (thường đi sau nhãn "BÊN A:", "Bên cho thuê...", "Bên bán...", "Bên mua bảo hiểm", "Ông/Bà:").
2. party_b_name: Tên đơn vị hoặc cá nhân Bên B (thường đi sau nhãn "BÊN B:", "Bên thuê...", "Bên mua...", "Doanh nghiệp bảo hiểm", "Ông/Bà:").
3. party_b_tax_code: Mã số thuế, Căn cước công dân (CCCD) hoặc CMND của Bên B (ví dụ nhãn "Mã số thuế: ...", "CCCD: ...", "Căn cước: ...", "CMND: ...").
4. party_b_legal_representative: Người đại diện hợp pháp của Bên B (ví dụ nhãn "Người đại diện: ...", "Đại diện ông(bà): ..."; nếu Bên B là cá nhân tự ký không có mục người đại diện riêng thì trả về null).
5. contract_value: Giá trị hợp đồng (ví dụ "Giá trị hợp đồng", "Tổng giá trị hàng hóa", "Tổng phí bảo hiểm / Số tiền bảo hiểm", "Giá thuê / Giá cước").
6. effective_date: Ngày lập, ngày ký hoặc ngày hiệu lực (thường ở câu đầu hợp đồng hoặc mục "Ngày hiệu lực Hợp đồng", ví dụ: "Hôm nay, ngày...").
7. payment_terms: Điều khoản, định kỳ hoặc phương thức thanh toán / đóng phí (ví dụ "thanh toán trong vòng...", "Định kỳ đóng phí: Hàng năm").

Mỗi trường là một object gồm hai khóa:
- "value": Giá trị trích xuất được, chép đúng nguyên văn từ tài liệu, không tự ý chuẩn hóa hay đổi định dạng.
- "quote": Đoạn văn nguyên văn trích từ tài liệu chứa giá trị trên; mỗi trường chỉ dùng một quote ngắn nhất có thể nhưng phải giữ nguyên nhãn đi cùng giá trị (ví dụ: "Mã số thuế: 0312345678", "Người đại diện: Nguyễn Văn A").

Quy tắc bắt buộc:
- Nếu tài liệu hoàn toàn KHÔNG có thông tin cho một trường, bắt buộc trả về: {"value": null, "quote": null}. Tuyệt đối không được bịa ra thông tin.
- Không suy đoán hoặc bổ sung dữ liệu không có trong hợp đồng.
"""


def build_extraction_messages(
    chunks: Sequence[dict[str, int | None | str]],
    validation_error: str | None = None,
) -> list[dict[str, str]]:
    """Tạo hội thoại prompt trích xuất cho mô hình LLM."""
    document = "\n".join(str(chunk["text"]) for chunk in chunks)
    user_prompt = f"Văn bản hợp đồng:\n---\n{document}\n---\n\nHãy trích xuất đúng 7 trường yêu cầu thành JSON:"
    if validation_error:
        user_prompt += (
            f"\n\nLƯU Ý: Lần gọi trước bị lỗi cấu trúc JSON hoặc schema: {validation_error}\n"
            "Hãy sửa lỗi và trả lời lại bằng một JSON object hợp lệ đầy đủ 7 trường."
        )
    return [
        {"role": "system", "content": SYSTEM_PROMPT},
        {"role": "user", "content": user_prompt},
    ]


RETRY_SYSTEM_PROMPT = """Bạn là trợ lý AI chuyên sửa lỗi trích xuất thông tin hợp đồng kinh tế tiếng Việt.
Chỉ trả về DUY NHẤT một JSON object hợp lệ (không markdown, không giải thích) chứa ĐÚNG các trường bị lỗi được liệt kê.

Mỗi trường là một object gồm hai khóa:
- "value": Giá trị chép đúng nguyên văn từ tài liệu, không tự ý đổi định dạng.
- "quote": Câu/đoạn nguyên văn ngắn nhất có mặt trong tài liệu chứa giá trị trên (kèm nhãn đi cùng nếu có).

Quy tắc bắt buộc:
- Tuyệt đối KHÔNG tự bịa quote hoặc sửa chữ trong tài liệu.
- Nếu tài liệu KHÔNG có thông tin cho trường đó, bắt buộc trả về: {"value": null, "quote": null}.
"""


def _describe_retry_reason(field: VerifiedField) -> str:
    """Chuyển trạng thái lỗi của verifier thành lời nhắc rõ ràng cho LLM."""
    if field.status == FieldStatus.QUOTE_NOT_FOUND:
        return "quote bạn đưa không xuất hiện trong tài liệu"
    if field.status == FieldStatus.VALUE_NOT_IN_QUOTE:
        return "giá trị không nằm trong quote"
    return f"không đạt kiểm chứng ({field.status.value})"


def build_retry_extraction_messages(
    chunks: Sequence[dict[str, int | None | str]],
    failed_fields: Sequence[VerifiedField],
    validation_error: str | None = None,
) -> list[dict[str, str]]:
    """Tạo prompt retry chỉ yêu cầu lại các trường lỗi kèm nguyên nhân kiểm chứng."""
    document = "\n".join(str(chunk["text"]) for chunk in chunks)
    error_lines = "\n".join(
        f"- {field.name}: {_describe_retry_reason(field)} "
        f"(lần trước value={field.value!r}, quote={field.quote!r})"
        for field in failed_fields
    )
    field_list = ", ".join(field.name for field in failed_fields)
    user_prompt = (
        f"Văn bản hợp đồng:\n---\n{document}\n---\n\n"
        f"Các trường sau kiểm chứng thất bại ở lần trước:\n{error_lines}\n\n"
        f"Hãy trích xuất lại CHỈ các trường [{field_list}] thành JSON object. "
        "Nếu tài liệu thực sự không có thông tin, trả về {\"value\": null, \"quote\": null}."
    )
    if validation_error:
        user_prompt += (
            f"\n\nLƯU Ý: Lần gọi trước bị lỗi cấu trúc JSON hoặc schema: {validation_error}\n"
            f"Hãy sửa lỗi và trả về JSON object hợp lệ chứa đủ các khóa: {field_list}."
        )
    return [
        {"role": "system", "content": RETRY_SYSTEM_PROMPT},
        {"role": "user", "content": user_prompt},
    ]


PARTY_SYSTEM_PROMPT = """Bạn là trợ lý AI chuyên trách trích xuất THÔNG TIN CÁC BÊN tham gia hợp đồng kinh tế tiếng Việt (party_extraction_agent).
Chỉ trả về DUY NHẤT một JSON object hợp lệ, không markdown (không dùng ```json), không kèm lời giải thích.

JSON phải chứa đầy đủ ĐÚNG 4 trường định danh sau (không thêm trường khác):
1. party_a_name: Tên đơn vị hoặc cá nhân Bên A (thường đi sau nhãn "BÊN A:", "Bên cho thuê...", "Bên bán...", "Bên mua bảo hiểm", "Ông/Bà:").
2. party_b_name: Tên đơn vị hoặc cá nhân Bên B (thường đi sau nhãn "BÊN B:", "Bên thuê...", "Bên mua...", "Doanh nghiệp bảo hiểm", "Ông/Bà:").
3. party_b_tax_code: Mã số thuế, Căn cước công dân (CCCD) hoặc CMND của Bên B (ví dụ nhãn "Mã số thuế: ...", "CCCD: ...", "Căn cước: ...", "CMND: ...").
4. party_b_legal_representative: Người đại diện hợp pháp của Bên B (ví dụ nhãn "Người đại diện: ...", "Đại diện ông(bà): ..."; nếu Bên B là cá nhân tự ký không có mục người đại diện riêng thì trả về null).

Mỗi trường là một object gồm hai khóa:
- "value": Giá trị nguyên văn trong tài liệu, không tự ý chuẩn hóa hay đổi định dạng.
- "quote": Đoạn văn nguyên văn ngắn nhất trích từ tài liệu chứa giá trị trên (kèm nhãn đi cùng nếu có).

Quy tắc bắt buộc:
- Nếu tài liệu KHÔNG có thông tin cho một trường, bắt buộc trả về: {"value": null, "quote": null}. Tuyệt đối không bịa đặt.
"""

TERMS_SYSTEM_PROMPT = """Bạn là trợ lý AI chuyên trách trích xuất ĐIỀU KHOẢN TÀI CHÍNH VÀ THỜI HẠN hợp đồng kinh tế tiếng Việt (contract_terms_extraction_agent).
Chỉ trả về DUY NHẤT một JSON object hợp lệ, không markdown (không dùng ```json), không kèm lời giải thích.

JSON phải chứa đầy đủ ĐÚNG 3 trường điều khoản sau (không thêm trường khác):
1. contract_value: Giá trị hợp đồng (ví dụ "Giá trị hợp đồng", "Tổng giá trị hàng hóa", "Tổng phí bảo hiểm / Số tiền bảo hiểm", "Giá thuê / Giá cước").
2. effective_date: Ngày lập, ngày ký hoặc ngày hiệu lực hợp đồng (ví dụ "Hôm nay, ngày...", "Ngày hiệu lực Hợp đồng: ...").
3. payment_terms: Điều khoản, định kỳ hoặc phương thức thanh toán / đóng phí (ví dụ tiến độ, tỷ lệ, thời hạn thanh toán, "Định kỳ đóng phí: ...").

Mỗi trường là một object gồm hai khóa:
- "value": Giá trị nguyên văn trong tài liệu, không tự ý chuẩn hóa hay đổi định dạng.
- "quote": Đoạn văn nguyên văn ngắn nhất trích từ tài liệu chứa giá trị trên (kèm nhãn đi cùng nếu có).

Quy tắc bắt buộc:
- Nếu tài liệu KHÔNG có thông tin cho một trường, bắt buộc trả về: {"value": null, "quote": null}. Tuyệt đối không bịa đặt.
"""


def build_party_extraction_messages(
    chunks: Sequence[dict[str, int | None | str]],
    validation_error: str | None = None,
) -> list[dict[str, str]]:
    """Tạo prompt trích xuất 4 trường định danh cho party_extraction_agent."""
    document = "\n".join(str(chunk["text"]) for chunk in chunks)
    user_prompt = (
        f"Các đoạn trích liên quan của hợp đồng:\n---\n{document}\n---\n\n"
        "Hãy trích xuất đúng 4 trường định danh (party_a_name, party_b_name, party_b_tax_code, party_b_legal_representative) thành JSON:"
    )
    if validation_error:
        user_prompt += (
            f"\n\nLƯU Ý: Lần gọi trước bị lỗi cấu trúc JSON hoặc schema: {validation_error}\n"
            "Hãy sửa lỗi và trả lời lại bằng một JSON object hợp lệ đầy đủ 4 trường trên."
        )
    return [
        {"role": "system", "content": PARTY_SYSTEM_PROMPT},
        {"role": "user", "content": user_prompt},
    ]


def build_terms_extraction_messages(
    chunks: Sequence[dict[str, int | None | str]],
    validation_error: str | None = None,
) -> list[dict[str, str]]:
    """Tạo prompt trích xuất 3 trường điều khoản cho contract_terms_extraction_agent."""
    document = "\n".join(str(chunk["text"]) for chunk in chunks)
    user_prompt = (
        f"Các đoạn trích liên quan của hợp đồng:\n---\n{document}\n---\n\n"
        "Hãy trích xuất đúng 3 trường điều khoản (contract_value, effective_date, payment_terms) thành JSON:"
    )
    if validation_error:
        user_prompt += (
            f"\n\nLƯU Ý: Lần gọi trước bị lỗi cấu trúc JSON hoặc schema: {validation_error}\n"
            "Hãy sửa lỗi và trả lời lại bằng một JSON object hợp lệ đầy đủ 3 trường trên."
        )
    return [
        {"role": "system", "content": TERMS_SYSTEM_PROMPT},
        {"role": "user", "content": user_prompt},
    ]


def build_agent_retry_messages(
    agent_role: str,
    chunks: Sequence[dict[str, int | None | str]],
    failed_fields: Sequence[VerifiedField],
    validation_error: str | None = None,
) -> list[dict[str, str]]:
    """Tạo prompt targeted retry chỉ gửi đúng các trường lỗi thuộc quyền sở hữu của agent."""
    role_desc = (
        "party_extraction_agent (chỉ phụ trách thông tin Bên A/Bên B)"
        if agent_role == "party"
        else "contract_terms_extraction_agent (chỉ phụ trách giá trị, ngày hiệu lực, thanh toán)"
    )
    base_messages = build_retry_extraction_messages(chunks, failed_fields, validation_error)
    base_messages[1]["content"] = f"[Vai trò: {role_desc}]\n" + base_messages[1]["content"]
    return base_messages
