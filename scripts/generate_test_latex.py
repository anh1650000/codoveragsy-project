"""Sinh bộ dữ liệu TEST (18 hợp đồng PDF biên dịch bằng LaTeX Tectonic) kèm ground truth và kiểm chứng chất lượng."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from dataclasses import dataclass
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.db.seed_data import MASTER_ENTITIES
from app.extraction.schema import ExtractedField, FieldStatus, RawExtraction
from app.guardrails.citation_verifier import EXTRACTION_FIELD_NAMES, CitationVerifier
from app.parsing.document_parser import parse_document

TEST_CONTRACTS_DIR = ROOT / "data" / "test" / "contracts"
TEST_GT_DIR = ROOT / "data" / "test" / "ground_truth"
TEST_LATEX_DIR = ROOT / "data" / "test" / "latex"

TEST_UNKNOWN_ENTITIES = [
    {
        "vat_code": "0388888801",
        "company_name": "Công ty TNHH Công nghệ Hải Đăng",
        "legal_representative": "Trần Nhật Quang",
        "max_contract_value": 1_200_000_000,
    },
    {
        "vat_code": "0388888802",
        "company_name": "Công ty Cổ phần Sông Hậu",
        "legal_representative": "Nguyễn Thị Bích Ngọc",
        "max_contract_value": 900_000_000,
    },
    {
        "vat_code": "0388888803",
        "company_name": "Công ty TNHH Đầu tư Thiên Long",
        "legal_representative": "Lê Minh Quân",
        "max_contract_value": 1_500_000_000,
    },
]
TEST_WRONG_REPS = ["Phạm Văn Giả", "Hoàng Thị Thanh Vân", "Đoàn Hữu Tín"]
PARTY_A_NAME = "Công ty TNHH Giải pháp Mekong"


@dataclass(frozen=True)
class TestSpec:
    idx: int
    scenario: str
    template: str
    seen_in_dev: bool
    entity_idx: int
    date_style: str
    amount_style: str
    branch_tax: bool = False
    conflicting_info: bool = False
    missing_field: str | None = None
    null_payment_terms: bool = False


TEST_SPECS: tuple[TestSpec, ...] = (
    # CLEAN (3)
    TestSpec(1, "CLEAN", "T1", True, 0, "vn_words", "vnd_words"),
    TestSpec(2, "CLEAN", "T4_TABULAR", False, 2, "slash", "vnd_parens", branch_tax=True),
    TestSpec(3, "CLEAN", "T5_MULTIPAGE_HEADER", False, 4, "en_month", "ty_trieu"),
    # WRONG_TAX_CODE (3)
    TestSpec(4, "WRONG_TAX_CODE", "T2", True, 1, "slash", "vnd_prefix"),
    TestSpec(5, "WRONG_TAX_CODE", "T4_TABULAR", False, 3, "iso", "vnd_words", branch_tax=True),
    TestSpec(6, "WRONG_TAX_CODE", "T6_ANNEX", False, 5, "dash", "vnd_parens", conflicting_info=True),
    # WRONG_REPRESENTATIVE (3)
    TestSpec(7, "WRONG_REPRESENTATIVE", "T3", True, 6, "dash", "vnd_suffix"),
    TestSpec(8, "WRONG_REPRESENTATIVE", "T5_MULTIPAGE_HEADER", False, 7, "vn_words", "trieu", branch_tax=True),
    TestSpec(9, "WRONG_REPRESENTATIVE", "T4_TABULAR", False, 8, "en_month", "vnd_parens", null_payment_terms=True),
    # OVER_LIMIT (3)
    TestSpec(10, "OVER_LIMIT", "T1", True, 9, "vn_words", "vnd_words"),
    TestSpec(11, "OVER_LIMIT", "T5_MULTIPAGE_HEADER", False, 0, "slash", "ty_trieu"),
    TestSpec(12, "OVER_LIMIT", "T6_ANNEX", False, 2, "iso", "vnd_parens", conflicting_info=True),
    # UNKNOWN_ENTITY (3)
    TestSpec(13, "UNKNOWN_ENTITY", "T2", True, 0, "slash", "vnd_prefix"),
    TestSpec(14, "UNKNOWN_ENTITY", "T4_TABULAR", False, 1, "vn_words", "vnd_parens", branch_tax=True),
    TestSpec(15, "UNKNOWN_ENTITY", "T6_ANNEX", False, 2, "en_month", "trieu"),
    # MISSING_FIELD (3)
    TestSpec(16, "MISSING_FIELD", "T3", True, 1, "dash", "vnd_suffix", missing_field="party_b_tax_code"),
    TestSpec(17, "MISSING_FIELD", "T5_MULTIPAGE_HEADER", False, 3, "vn_words", "vnd_words", missing_field="contract_value", null_payment_terms=True),
    TestSpec(18, "MISSING_FIELD", "T6_ANNEX", False, 5, "slash", "vnd_parens", missing_field="party_b_tax_code", conflicting_info=True),
)


def find_tectonic_bin() -> Path:
    """Tìm tectonic.exe trong .venv/Scripts hoặc PATH hệ thống."""
    venv_tectonic = ROOT / ".venv" / "Scripts" / "tectonic.exe"
    if venv_tectonic.is_file():
        return venv_tectonic
    which_path = shutil.which("tectonic")
    if which_path:
        return Path(which_path)
    raise FileNotFoundError(
        "Không tìm thấy tectonic để biên dịch LaTeX. Cài đặt tại .venv/Scripts/tectonic.exe hoặc PATH."
    )


def _tex_escape(text: str) -> str:
    """Escape các ký tự đặc biệt của LaTeX nhưng giữ nguyên Unicode tiếng Việt."""
    replacements = (
        ("\\", r"\textbackslash{}"),
        ("&", r"\&"),
        ("%", r"\%"),
        ("$", r"\$"),
        ("#", r"\#"),
        ("_", r"\_"),
        ("{", r"\{"),
        ("}", r"\}"),
    )
    out = text
    for old, new in replacements:
        out = out.replace(old, new)
    return out


def _format_dots(value: int) -> str:
    return f"{value:,}".replace(",", ".")


def _format_date(d: date, style: str) -> str:
    if style == "vn_words":
        return f"ngày {d.day:02d} tháng {d.month:02d} năm {d.year}"
    if style == "slash":
        return d.strftime("%d/%m/%Y")
    if style == "dash":
        return d.strftime("%d-%m-%Y")
    if style == "iso":
        return d.isoformat()
    if style == "en_month":
        months = (
            "", "January", "February", "March", "April", "May", "June",
            "July", "August", "September", "October", "November", "December",
        )
        return f"{months[d.month]} {d.day}, {d.year}"
    return d.strftime("%d/%m/%Y")


def _number_to_vn_words(amount: int) -> str:
    """Mô tả bằng chữ gọn cho các mốc triệu/tỷ dùng trong hợp đồng."""
    billions, rem = divmod(amount, 1_000_000_000)
    millions = rem // 1_000_000
    parts: list[str] = []
    if billions:
        parts.append(f"{billions} tỷ")
    if millions:
        parts.append(f"{millions} triệu")
    if not parts:
        return f"{_format_dots(amount)} đồng"
    return " ".join(parts) + " đồng"


def _format_amount(value: int, style: str) -> str:
    if style == "vnd_words":
        return f"{_format_dots(value)} đồng (Bằng chữ: {_number_to_vn_words(value)})"
    if style == "vnd_parens":
        return f"{_format_dots(value)} VNĐ (Bằng chữ: {_number_to_vn_words(value)})"
    if style == "vnd_prefix":
        return f"VND {_format_dots(value)}"
    if style == "vnd_suffix":
        return f"{_format_dots(value)} VNĐ"
    if style == "ty_trieu":
        billions, rem = divmod(value, 1_000_000_000)
        millions = rem // 1_000_000
        if billions and millions:
            return f"{billions} tỷ {millions} triệu đồng"
        if billions:
            return f"{billions} tỷ đồng"
        return f"{millions} triệu đồng"
    if style == "trieu":
        return f"{value // 1_000_000} triệu đồng"
    return f"{_format_dots(value)} đồng"


def _expected_overall(scenario: str) -> str:
    if scenario == "CLEAN":
        return "CLEAN"
    if scenario == "MISSING_FIELD":
        return "NEEDS_REVIEW"
    return "DISCREPANCY_FOUND"


def _expected_errors(scenario: str) -> list[str]:
    return {
        "CLEAN": [],
        "WRONG_TAX_CODE": ["IDENTITY_MISMATCH"],
        "WRONG_REPRESENTATIVE": ["IDENTITY_MISMATCH"],
        "OVER_LIMIT": ["VALUE_OVER_LIMIT"],
        "UNKNOWN_ENTITY": ["ENTITY_NOT_FOUND"],
        "MISSING_FIELD": ["NEEDS_HUMAN_REVIEW"],
    }[scenario]


def _render_latex_document(
    spec: TestSpec,
    *,
    contract_no: str,
    date_text: str,
    party_b_name: str,
    tax_display: str | None,
    representative: str,
    amount_text: str | None,
    payment_text: str | None,
    distractor_note: str | None,
) -> tuple[str, dict[str, str | None]]:
    """Sinh mã nguồn LaTeX theo template và trả kèm gold_quotes tương ứng."""
    tax_line = f"Mã số thuế: {tax_display}." if tax_display else None
    rep_line = f"Người đại diện: {representative}."
    party_a_line = f"BÊN A: {PARTY_A_NAME}"
    party_b_line = f"BÊN B: {party_b_name}"
    date_line = f"Hôm nay, {date_text}, các bên gồm:"
    amount_line = f"Giá trị hợp đồng: {amount_text}." if amount_text else None

    if spec.template in {"T1", "T2", "T3"}:
        title = {
            "T1": "HỢP ĐỒNG CUNG CẤP DỊCH VỤ",
            "T2": f"HỢP ĐỒNG KINH TẾ SỐ {spec.idx}/2026/HĐKT",
            "T3": "THỎA THUẬN THỰC HIỆN CÔNG VIỆC",
        }[spec.template]
        body_lines = [
            f"\\begin{{center}}\\textbf{{\\Large {_tex_escape(title)}}}\\end{{center}}",
            f"\\noindent Số: {_tex_escape(contract_no)}\\\\",
            f"\\noindent {_tex_escape(date_line)}\\\\",
            f"\\noindent {_tex_escape(party_a_line)}\\\\",
            f"\\noindent {_tex_escape(party_b_line)}\\\\",
        ]
        if tax_line:
            body_lines.append(f"\\noindent {_tex_escape(tax_line)}\\\\")
        body_lines.append(f"\\noindent {_tex_escape(rep_line)}\\\\")
        if amount_line:
            body_lines.append(f"\\noindent {_tex_escape(amount_line)}\\\\")
        if payment_text:
            body_lines.append(f"\\noindent {_tex_escape(payment_text)}\\\\")
        body_lines.append(r"\noindent Hai bên thống nhất thực hiện đúng các điều khoản của hợp đồng này.")
        content_tex = "\n".join(body_lines)
        header_title = title

    elif spec.template == "T4_TABULAR":
        header_title = f"HỢP ĐỒNG DỊCH VỤ SỐ {contract_no}"
        tax_cell = _tex_escape(tax_line) if tax_line else "Không kê khai"
        amt_cell = _tex_escape(amount_line) if amount_line else "Theo phụ lục thỏa thuận riêng"
        pay_cell = _tex_escape(payment_text) if payment_text else "Hai bên tự thỏa thuận khi xuất hóa đơn."
        effective_clause = f"Ngày hiệu lực: {date_text}."
        date_line = effective_clause

        content_tex = f"""\\begin{{center}}
\\textbf{{\\Large HỢP ĐỒNG DỊCH VỤ KỸ THUẬT}}\\\\
\\small Số: {_tex_escape(contract_no)}
\\end{{center}}
\\vspace{{4pt}}
\\noindent {_tex_escape(effective_clause)} Hai bên thống nhất ký kết hợp đồng với thông tin chi tiết trong bảng dưới đây:\\\\[8pt]
\\begin{{tabularx}}{{\\textwidth}}{{|p{{4.2cm}}|X|}}
\\hline
\\textbf{{Bên A (Bên thuê)}} & {_tex_escape(party_a_line)} \\\\
\\hline
\\textbf{{Bên B (Đối tác)}} & {_tex_escape(party_b_line)} \\\\
\\hline
\\textbf{{Mã số thuế Bên B}} & {tax_cell} \\\\
\\hline
\\textbf{{Người đại diện Bên B}} & {_tex_escape(rep_line)} \\\\
\\hline
\\end{{tabularx}}

\\vspace{{10pt}}
\\noindent\\textbf{{Điều 1. Phạm vi công việc và giá trị}}\\\\
Bên B thực hiện triển khai và bàn giao hệ thống phần mềm đúng tiến độ cho Bên A theo các tiêu chuẩn kỹ thuật đã thống nhất giữa hai bên.
{_tex_escape(amt_cell)}\\\\
\\textbf{{Điều 2. Thanh toán}}\\\\
{_tex_escape(pay_cell)}

\\newpage
\\noindent\\textbf{{Điều 3. Cam kết chung và hiệu lực}}\\\\
Hợp đồng này được lập thành 02 (hai) bản có giá trị pháp lý như nhau, mỗi bên giữ 01 bản để thực hiện. Mọi sửa đổi, bổ sung phải được lập thành văn bản có xác nhận của người đại diện hợp pháp hai bên.\\\\[20pt]
\\noindent\\begin{{minipage}}[t]{{0.48\\textwidth}}
\\centering\\textbf{{ĐẠI DIỆN BÊN A}}\\\\[36pt]
(Ký, ghi rõ họ tên)
\\end{{minipage}}
\\hfill
\\begin{{minipage}}[t]{{0.48\\textwidth}}
\\centering\\textbf{{ĐẠI DIỆN BÊN B}}\\\\[36pt]
{_tex_escape(representative)}
\\end{{minipage}}"""

    elif spec.template == "T5_MULTIPAGE_HEADER":
        header_title = f"HĐKT/{contract_no}"
        effective_clause = f"Hợp đồng có hiệu lực kể từ ngày {date_text}."
        date_line = effective_clause
        pay_clause = payment_text or "Chuyển khoản theo biên bản đối chiếu từng giai đoạn."
        tax_clause = f"Mã số thuế Bên B là {tax_display}." if tax_display else None
        tax_line = tax_clause
        rep_line = f"Đại diện theo pháp luật Bên B: {representative}."
        party_a_line = f"Đơn vị Bên A: {PARTY_A_NAME}."
        party_b_line = f"Đơn vị Bên B: {party_b_name}."
        amount_line = f"Tổng giá trị hợp đồng trọn gói: {amount_text}." if amount_text else None

        content_tex = f"""\\begin{{center}}
\\textbf{{\\Large CỘNG HÒA XÃ HỘI CHỦ NGHĨA VIỆT NAM}}\\\\
\\textbf{{Độc lập - Tự do - Hạnh phúc}}\\\\[6pt]
\\textbf{{\\Large HỢP ĐỒNG CUNG ỨNG GIẢI PHÁP CÔNG NGHỆ}}\\\\
Số hiệu: {_tex_escape(contract_no)}
\\end{{center}}
\\vspace{{6pt}}
\\noindent\\textbf{{Điều 1. Thông tin các bên tham gia}}\\\\
{_tex_escape(party_a_line)}\\\\
{_tex_escape(party_b_line)}\\\\
{(_tex_escape(tax_clause) + "\\\\") if tax_clause else ""}
{_tex_escape(rep_line)}

\\vspace{{8pt}}
\\noindent\\textbf{{Điều 2. Thời hạn hiệu lực và trách nhiệm bàn giao}}\\\\
{_tex_escape(effective_clause)} Bên B có trách nhiệm bố trí nhân sự đáp ứng đầy đủ năng lực kỹ thuật, bảo mật dữ liệu và bàn giao đầy đủ tài liệu hướng dẫn vận hành cho Bên A trong suốt thời gian thực hiện hợp đồng.

\\newpage
\\noindent\\textbf{{Điều 3. Giá trị hợp đồng và phương thức thanh toán}}\\\\
{(_tex_escape(amount_line) + "\\\\") if amount_line else "Giá trị hợp đồng chưa được ấn định trong văn bản này.\\\\"}
{_tex_escape(pay_clause) if payment_text else ""}

\\vspace{{8pt}}
\\noindent\\textbf{{Điều 4. Giải quyết tranh chấp}}\\\\
Hai bên ưu tiên thương lượng hòa giải; trường hợp không đạt thỏa thuận sẽ đưa ra Tòa án có thẩm quyền giải quyết theo quy định pháp luật hiện hành."""

    else:  # T6_ANNEX
        header_title = f"HĐ-{contract_no}-PL01"
        effective_clause = f"Ngày ký kết và hiệu lực: {date_text}."
        date_line = effective_clause
        tax_line = f"Mã số thuế đối tác: {tax_display}." if tax_display else None
        rep_line = f"Người đại diện pháp luật Bên B: {representative}."
        party_a_line = f"Bên A (Chủ đầu tư): {PARTY_A_NAME}."
        party_b_line = f"Bên B (Nhà thầu): {party_b_name}."
        amount_line = f"Giá trị hợp đồng chính thức tại Phụ lục 01: {amount_text}." if amount_text else None
        conflict_block = f"\\noindent\\textit{{Ghi chú đối chiếu: {_tex_escape(distractor_note)}}}\\\\[6pt]" if distractor_note else ""
        pay_block = _tex_escape(payment_text) if payment_text else "Điều khoản thanh toán áp dụng theo thỏa thuận riêng."

        content_tex = f"""\\begin{{center}}
\\textbf{{\\Large HỢP ĐỒNG TRIỂN KHAI DỊCH VỤ \\& PHỤ LỤC ĐÍNH KÈM}}\\\\
Số hợp đồng: {_tex_escape(contract_no)}
\\end{{center}}
\\vspace{{6pt}}
\\noindent\\textbf{{Phần I. Thông tin pháp lý các bên}}\\\\
{_tex_escape(effective_clause)}\\\\
{_tex_escape(party_a_line)}\\\\
{_tex_escape(party_b_line)}\\\\
{(_tex_escape(tax_line) + "\\\\") if tax_line else ""}
{_tex_escape(rep_line)}

\\vspace{{8pt}}
\\noindent\\textbf{{Phần II. Quy định chung}}\\\\
{conflict_block}
Hai bên cam kết tuân thủ quy định bảo mật, tiến độ nghiệm thu và chỉ công nhận các số liệu chính thức tại Phụ lục 01 đính kèm khi có sai khác diễn giải trong phần tóm tắt.

\\newpage
\\noindent\\textbf{{PHỤ LỤC 01: GIÁ TRỊ VÀ TIẾN ĐỘ THANH TOÁN}}\\\\[6pt]
\\begin{{tabularx}}{{\\textwidth}}{{|l|X|}}
\\hline
\\textbf{{Hạng mục}} & \\textbf{{Nội dung chi tiết}} \\\\
\\hline
Giá trị thanh toán & {_tex_escape(amount_line) if amount_line else "Chưa chốt giá trị"} \\\\
\\hline
Điều khoản thanh toán & {pay_block} \\\\
\\hline
\\end{{tabularx}}"""

    tex_source = rf"""\documentclass[12pt,a4paper]{{article}}
\usepackage{{fontspec}}
\usepackage{{geometry}}
\usepackage{{fancyhdr}}
\usepackage{{tabularx}}
\geometry{{margin=2cm, headheight=16pt}}
\setmainfont{{Arial}}
\pagestyle{{fancy}}
\fancyhf{{}}
\lhead{{{_tex_escape(header_title)}}}
\rhead{{Trang \thepage}}
\renewcommand{{\headrulewidth}}{{0.4pt}}
\begin{{document}}
{content_tex}
\end{{document}}
"""

    gold_quotes = {
        "party_a_name": party_a_line,
        "party_b_name": party_b_line,
        "party_b_tax_code": tax_line,
        "party_b_legal_representative": rep_line,
        "contract_value": amount_line,
        "effective_date": date_line,
        "payment_terms": payment_text,
    }
    return tex_source, gold_quotes


def build_test_case(spec: TestSpec) -> tuple[str, dict]:
    """Tạo nội dung LaTeX và ground truth chuẩn cho một hồ sơ TEST."""
    if spec.scenario == "UNKNOWN_ENTITY":
        entity = TEST_UNKNOWN_ENTITIES[spec.entity_idx]
    else:
        entity = MASTER_ENTITIES[spec.entity_idx]

    tax_code: str | None = entity["vat_code"]
    representative = entity["legal_representative"]
    value: int | None = min(650_000_000, int(entity["max_contract_value"]))
    if spec.scenario == "WRONG_TAX_CODE":
        tax_code = f"037{spec.idx:07d}"
    if spec.scenario == "WRONG_REPRESENTATIVE":
        representative = TEST_WRONG_REPS[spec.idx % len(TEST_WRONG_REPS)]
    if spec.scenario == "OVER_LIMIT":
        value = int(entity["max_contract_value"]) + 350_000_000
    if spec.missing_field == "party_b_tax_code":
        tax_code = None
    elif spec.missing_field == "contract_value":
        value = None

    tax_display = f"{tax_code}-001" if (tax_code and spec.branch_tax) else tax_code
    d = date(2026, 1 + ((spec.idx * 2) % 11), 3 + ((spec.idx * 3) % 24))
    date_text = _format_date(d, spec.date_style)
    amount_text = _format_amount(value, spec.amount_style) if value is not None else None

    payment_options = (
        "Bên A thanh toán 100% giá trị hợp đồng trong vòng 20 ngày kể từ ngày ký biên bản nghiệm thu.",
        "Thanh toán chia làm 02 đợt: đợt 1 tạm ứng 40% sau khi ký, đợt 2 thanh toán 60% sau nghiệm thu.",
        "Thời hạn thanh toán: 30 ngày làm việc kể từ khi nhận đủ hóa đơn tài chính hợp lệ.",
    )
    payment_text = None if spec.null_payment_terms else payment_options[spec.idx % len(payment_options)]

    distractor_note: str | None = None
    if spec.conflicting_info:
        if spec.scenario == "OVER_LIMIT":
            distractor_note = (
                "Khoản tạm dự toán ban đầu từng ghi 400.000.000 đồng, "
                "tuy nhiên trường hợp có sai khác thì giá trị chính thức tại Phụ lục 01 được ưu tiên áp dụng."
            )
        elif spec.scenario == "WRONG_TAX_CODE":
            distractor_note = (
                f"Hồ sơ nháp trước đây ghi mã tham chiếu nội bộ {entity['vat_code']}, "
                f"nhưng mã số thuế pháp lý kê khai trên hợp đồng này là {tax_display}."
            )
        else:
            distractor_note = (
                "Dự thảo từng đề xuất thời hạn thanh toán 07 ngày; "
                "nội dung chính thức áp dụng theo bảng tại Phụ lục 01."
            )

    file_name = f"test_{spec.idx:03d}.pdf"
    contract_no = f"T-{spec.idx:03d}/2026/HĐDV"
    tex_source, gold_quotes = _render_latex_document(
        spec,
        contract_no=contract_no,
        date_text=date_text,
        party_b_name=entity["company_name"],
        tax_display=tax_display,
        representative=representative,
        amount_text=amount_text,
        payment_text=payment_text,
        distractor_note=distractor_note,
    )

    truth = {
        "file": file_name,
        "template": spec.template,
        "template_seen_in_dev": spec.seen_in_dev,
        "scenario": spec.scenario,
        "conflicting_info": spec.conflicting_info,
        "fields": {
            "party_a_name": PARTY_A_NAME,
            "party_b_name": entity["company_name"],
            "party_b_tax_code": tax_code,
            "party_b_legal_representative": representative,
            "contract_value": value,
            "effective_date": d.isoformat(),
            "payment_terms": payment_text,
        },
        "gold_quotes": gold_quotes,
        "expected_overall_result": _expected_overall(spec.scenario),
        "expected_audit_error_types": _expected_errors(spec.scenario),
    }
    return tex_source, truth


def compile_tex_to_pdf(tectonic_bin: Path, tex_path: Path, out_dir: Path) -> None:
    """Biên dịch file .tex sang PDF bằng Tectonic."""
    cmd = [str(tectonic_bin), "-X", "compile", str(tex_path), "--outdir", str(out_dir)]
    proc = subprocess.run(cmd, capture_output=True, text=True, check=False)
    if proc.returncode != 0:
        raise RuntimeError(
            f"Biên dịch LaTeX thất bại cho {tex_path.name}:\n{proc.stdout}\n{proc.stderr}"
        )


def verify_generated_test_set(truths: list[dict]) -> None:
    """Kiểm tra text layer của mọi PDF và xác nhận mọi gold_quote đều pass CitationVerifier."""
    verifier = CitationVerifier(threshold=85.0)
    for truth in truths:
        pdf_path = TEST_CONTRACTS_DIR / truth["file"]
        chunks = parse_document(pdf_path)
        full_text = " ".join(str(c["text"]) for c in chunks)
        if len(full_text) < 120:
            raise AssertionError(f"PDF {truth['file']} trích text quá ngắn ({len(full_text)} ký tự)")

        tax_val = truth["fields"].get("party_b_tax_code")
        if tax_val and tax_val not in full_text:
            raise AssertionError(f"PDF {truth['file']} không chứa MST kỳ vọng {tax_val}")

        # Dựng RawExtraction chuẩn từ ground truth + gold_quotes để test verifier
        raw_payload: dict[str, ExtractedField] = {}
        for fname in EXTRACTION_FIELD_NAMES:
            val = truth["fields"].get(fname)
            if fname == "contract_value" and val is not None:
                val_str = f"{int(val):,}".replace(",", ".") + " đồng"
            elif fname == "effective_date" and val is not None:
                val_str = date.fromisoformat(str(val)).strftime("%d/%m/%Y")
            elif val is not None:
                val_str = str(val)
            else:
                val_str = None
            quote = truth["gold_quotes"].get(fname)
            raw_payload[fname] = ExtractedField(value=val_str, quote=quote)

        verified = verifier.verify(RawExtraction(**raw_payload), chunks)
        for vf in verified:
            if vf.value is not None and vf.status != FieldStatus.VERIFIED:
                raise AssertionError(
                    f"gold_quote không qua verifier ở {truth['file']}.{vf.name}: "
                    f"status={vf.status.value}, score={vf.match_score}, quote={vf.quote!r}"
                )


def generate_test_dataset() -> None:
    """Sinh đủ 18 hợp đồng TEST từ LaTeX, kiểm chứng chất lượng và in bảng phân bố."""
    tectonic_bin = find_tectonic_bin()
    TEST_CONTRACTS_DIR.mkdir(parents=True, exist_ok=True)
    TEST_GT_DIR.mkdir(parents=True, exist_ok=True)
    TEST_LATEX_DIR.mkdir(parents=True, exist_ok=True)

    truths: list[dict] = []
    for spec in TEST_SPECS:
        tex_source, truth = build_test_case(spec)
        stem = Path(truth["file"]).stem
        tex_path = TEST_LATEX_DIR / f"{stem}.tex"
        tex_path.write_text(tex_source, encoding="utf-8")

        compile_tex_to_pdf(tectonic_bin, tex_path, TEST_CONTRACTS_DIR)
        gt_path = TEST_GT_DIR / f"{truth['file']}.json"
        gt_path.write_text(json.dumps(truth, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        truths.append(truth)
        print(f"Đã biên dịch {truth['file']} ({truth['template']}, seen={truth['template_seen_in_dev']}, {truth['scenario']})")

    verify_generated_test_set(truths)
    print(f"Kiểm tra tự động thành công toàn bộ {len(truths)} PDF TEST (text layer + gold_quotes 100% VERIFIED).")


if __name__ == "__main__":
    generate_test_dataset()
