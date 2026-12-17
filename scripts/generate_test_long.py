"""Sinh bộ hợp đồng test dài 10-15 trang (~5000-7000 tokens) bằng LaTeX Tectonic tại data/test_long/."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from dataclasses import dataclass
from datetime import date
from pathlib import Path

import pdfplumber

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.db.seed_data import MASTER_ENTITIES
from app.extraction.schema import ExtractedField, FieldStatus, RawExtraction
from app.guardrails.citation_verifier import EXTRACTION_FIELD_NAMES, CitationVerifier
from app.parsing.document_parser import parse_document
from app.retrieval.context_router import HybridContextRouter, compute_retrieval_recall, estimate_tokens
from scripts.generate_test_latex import (
    PARTY_A_NAME,
    TEST_UNKNOWN_ENTITIES,
    TEST_WRONG_REPS,
    _format_amount,
    _format_date,
    _tex_escape,
    find_tectonic_bin,
)

LONG_CONTRACTS_DIR = ROOT / "data" / "test_long" / "contracts"
LONG_GT_DIR = ROOT / "data" / "test_long" / "ground_truth"
LONG_LATEX_DIR = ROOT / "data" / "test_long" / "latex"


@dataclass(frozen=True)
class LongTestSpec:
    idx: int
    scenario: str
    template: str
    entity_idx: int
    date_style: str
    amount_style: str
    branch_tax: bool = False
    conflicting_field: str | None = None
    missing_field: str | None = None


LONG_SPECS: tuple[LongTestSpec, ...] = (
    LongTestSpec(1, "CLEAN", "TL1_ENTERPRISE", 0, "vn_words", "vnd_words"),
    LongTestSpec(2, "WRONG_TAX_CODE", "TL2_SLA_ANNEX", 2, "slash", "vnd_parens", branch_tax=True),
    LongTestSpec(3, "WRONG_REPRESENTATIVE", "TL1_ENTERPRISE", 4, "en_month", "ty_trieu"),
    LongTestSpec(4, "OVER_LIMIT", "TL2_SLA_ANNEX", 6, "dash", "vnd_parens"),
    LongTestSpec(5, "UNKNOWN_ENTITY", "TL1_ENTERPRISE", 0, "iso", "vnd_prefix", branch_tax=True),
    LongTestSpec(6, "MISSING_FIELD", "TL2_SLA_ANNEX", 8, "vn_words", "vnd_words", missing_field="party_b_tax_code"),
    LongTestSpec(7, "INTERNAL_CONFLICT", "TL2_SLA_ANNEX", 1, "slash", "vnd_parens", conflicting_field="contract_value"),
    LongTestSpec(8, "INTERNAL_CONFLICT", "TL1_ENTERPRISE", 3, "dash", "vnd_words", conflicting_field="party_b_tax_code"),
)


def _build_filler_legal_sections(spec_idx: int) -> str:
    """Sinh các điều khoản pháp lý dài (bảo mật, SLA, bảo hành, bất khả kháng...) để đạt 10-15 trang."""
    topics = (
        ("Điều 4. Quy chuẩn kỹ thuật và bàn giao sản phẩm",
         "Bên B cam kết tổ chức đội ngũ kỹ sư có chứng chỉ chuyên môn phù hợp để khảo sát, phân tích nghiệp vụ, "
         "lập tài liệu thiết kế kiến trúc hệ thống, kiểm thử đơn vị, kiểm thử tích hợp và kiểm thử chấp nhận người dùng. "
         "Mỗi giai đoạn bàn giao phải kèm biên bản xác nhận khối lượng hoàn thành, nhật ký kiểm thử không còn lỗi nghiêm trọng "
         "mức độ 1 hoặc mức độ 2 và tài liệu hướng dẫn vận hành chi tiết bằng tiếng Việt cho bộ phận kỹ thuật của Bên A."),
        ("Điều 5. Cam kết mức độ sẵn sàng dịch vụ (SLA)",
         "Hệ thống phần mềm sau khi đưa vào vận hành chính thức phải duy trì tỷ lệ sẵn sàng tối thiểu 99,5% tính theo chu kỳ tháng. "
         "Thời gian phản hồi khi tiếp nhận yêu cầu hỗ trợ sự cố khẩn cấp không vượt quá 30 phút kể từ lúc Bên A gửi thông báo "
         "qua hệ thống quản lý sự cố hoặc thư điện tử chính thức. Thời gian khắc phục triệt để sự cố nghiêm trọng tối đa là 04 giờ làm việc "
         "và sự cố thông thường là 24 giờ làm việc, không bao gồm thời gian bảo trì định kỳ đã được hai bên thông báo trước ít nhất 48 giờ."),
        ("Điều 6. Bảo mật thông tin và an toàn dữ liệu",
         "Mọi thông tin tài chính, dữ liệu khách hàng, mã nguồn, cấu hình hạ tầng mạng, tài liệu quy trình nội bộ và bí mật kinh doanh "
         "mà một bên tiếp cận được từ bên còn lại trong quá trình thương thảo và thực hiện hợp đồng đều được xem là thông tin mật. "
         "Bên tiếp nhận thông tin mật không được sao chép, chuyển giao, công bố hoặc sử dụng cho bất kỳ mục đích nào ngoài phạm vi thực hiện hợp đồng "
         "trong thời gian hiệu lực và kéo dài tối thiểu 05 năm sau khi hợp đồng chấm dứt hoặc thanh lý hoàn tất."),
        ("Điều 7. Quyền sở hữu trí tuệ",
         "Toàn bộ mã nguồn tùy biến, cấu trúc cơ sở dữ liệu, tài liệu thiết kế, kịch bản kiểm thử và các sản phẩm trung gian được tạo lập riêng "
         "để phục vụ hợp đồng này thuộc quyền sở hữu hợp pháp của Bên A ngay sau khi Bên A hoàn thành nghĩa vụ nghiệm thu tương ứng. "
         "Đối với các thư viện mã nguồn mở hoặc nền tảng lõi do Bên B phát triển từ trước khi ký hợp đồng, Bên B cấp cho Bên A quyền sử dụng "
         "không độc quyền, không giới hạn thời gian trong phạm vi hoạt động nội bộ của Bên A và các đơn vị thành viên trực thuộc."),
        ("Điều 8. Bảo hành và bảo trì sau nghiệm thu",
         "Thời gian bảo hành kỹ thuật là 12 tháng kể từ ngày hai bên ký biên bản nghiệm thu tổng thể và bàn giao đưa vào khai thác chính thức. "
         "Trong thời gian bảo hành, Bên B có trách nhiệm sửa chữa miễn phí toàn bộ lỗi phát sinh do khiếm khuyết lập trình hoặc sai lệch thiết kế so với "
         "tài liệu đặc tả yêu cầu đã phê duyệt. Bên B phải bố trí đầu mối kỹ thuật tiếp nhận yêu cầu trong giờ hành chính và duy trì nhật ký xử lý "
         "để làm cơ sở đánh giá chất lượng dịch vụ định kỳ hàng quý giữa đại diện kỹ thuật của hai bên."),
        ("Điều 9. Phạt vi phạm và bồi thường thiệt hại",
         "Trường hợp một bên chậm thực hiện nghĩa vụ tiến độ hoặc nghĩa vụ phối hợp quá 05 ngày làm việc mà không có lý do chính đáng bằng văn bản, "
         "bên vi phạm phải chịu mức phạt hành chính hợp đồng bằng 0,05 phần trăm giá trị phần nghĩa vụ bị vi phạm cho mỗi ngày chậm trễ, "
         "tổng mức phạt vi phạm tối đa không vượt quá 08 phần trăm phần nghĩa vụ hợp đồng bị vi phạm theo quy định của Luật Thương mại hiện hành. "
         "Ngoài tiền phạt vi phạm, bên gây thiệt hại trực tiếp còn phải bồi thường chi phí khắc phục hợp lý có chứng từ hợp lệ."),
        ("Điều 10. Sự kiện bất khả kháng",
         "Sự kiện bất khả kháng là sự kiện xảy ra một cách khách quan không thể lường trước được và không thể khắc phục được mặc dù đã áp dụng "
         "mọi biện pháp cần thiết và khả năng cho phép, bao gồm thiên tai, hỏa hoạn, động đất, dịch bệnh theo công bố của cơ quan nhà nước có thẩm quyền, "
         "chiến tranh, đình công diện rộng hoặc sự cố gián đoạn hạ tầng viễn thông quốc gia. Bên gặp sự kiện bất khả kháng phải thông báo bằng văn bản "
         "trong vòng 03 ngày làm việc kể từ ngày phát sinh để hai bên bàn bạc gia hạn tiến độ phù hợp."),
        ("Điều 11. Sửa đổi, bổ sung và chấm dứt hợp đồng",
         "Mọi điều chỉnh liên quan đến phạm vi công việc, tiêu chuẩn kỹ thuật, nhân sự chủ chốt hoặc tiến độ triển khai chỉ có giá trị pháp lý "
         "khi được lập thành phụ lục sửa đổi có chữ ký của đại diện có thẩm quyền hai bên. Hợp đồng có thể được chấm dứt trước thời hạn theo thỏa thuận chung "
         "hoặc khi một bên vi phạm nghiêm trọng nghĩa vụ cơ bản mà không khắc phục trong thời hạn 15 ngày làm việc kể từ ngày nhận được văn bản nhắc nhở chính thức."),
        ("Điều 12. Luật áp dụng và giải quyết tranh chấp",
         "Hợp đồng này được giải thích và điều chỉnh theo pháp luật nước Cộng hòa Xã hội Chủ nghĩa Việt Nam. Mọi bất đồng phát sinh trong quá trình thực hiện "
         "trước hết được giải quyết thông qua thương lượng thiện chí giữa lãnh đạo hai bên trong thời hạn 30 ngày kể từ ngày phát sinh tranh chấp. "
         "Nếu thương lượng không đạt kết quả, một trong hai bên có quyền khởi kiện tại Tòa án nhân dân có thẩm quyền nơi Bên A đặt trụ sở chính."),
    )
    blocks: list[str] = []
    for title, para in topics:
        blocks.append(f"\\vspace{{8pt}}\n\\noindent\\textbf{{{_tex_escape(title)}}}\\\\")
        # Lặp lại 6 đoạn con chi tiết cho mỗi điều khoản để tạo độ dài 10-15 trang (~5500-7000 tokens).
        for sub_idx in range(1, 7):
            blocks.append(
                f"\\noindent {sub_idx}. {_tex_escape(para)} "
                f"Hai bên lưu giữ đầy đủ hồ sơ điện tử và biên bản làm việc liên quan đến mục {sub_idx} của {_tex_escape(title.split('.')[0])} "
                "làm tài liệu đối chiếu khi nghiệm thu định kỳ hàng quý và quyết toán cuối kỳ.\\par\\vspace{4pt}"
            )
    return "\n".join(blocks)


def build_long_test_case(spec: LongTestSpec) -> tuple[str, dict]:
    """Sinh mã nguồn LaTeX hợp đồng 10-15 trang và đáp án ground truth chuẩn."""
    entity = TEST_UNKNOWN_ENTITIES[spec.entity_idx] if spec.scenario == "UNKNOWN_ENTITY" else MASTER_ENTITIES[spec.entity_idx]
    tax_code: str | None = entity["vat_code"]
    representative = entity["legal_representative"]
    value: int | None = min(650_000_000, int(entity["max_contract_value"]))

    if spec.scenario == "WRONG_TAX_CODE":
        tax_code = f"038{spec.idx:07d}"
    elif spec.scenario == "WRONG_REPRESENTATIVE":
        representative = TEST_WRONG_REPS[spec.idx % len(TEST_WRONG_REPS)]
    elif spec.scenario == "OVER_LIMIT":
        value = int(entity["max_contract_value"]) + 450_000_000
    if spec.missing_field == "party_b_tax_code":
        tax_code = None

    tax_display = f"{tax_code}-001" if (tax_code and spec.branch_tax) else tax_code
    d = date(2026, 2 + (spec.idx % 9), 5 + (spec.idx * 2) % 20)
    date_text = _format_date(d, spec.date_style)
    amount_text = _format_amount(value, spec.amount_style) if value is not None else None
    payment_text = (
        "Thanh toán chia làm 02 đợt: đợt 1 tạm ứng 40% trong vòng 10 ngày sau khi ký, "
        "đợt 2 thanh toán 60% trong vòng 20 ngày sau khi nghiệm thu."
    )

    contract_no = f"L-{spec.idx:03d}/2026/HĐKT-DAIHAN"
    header_title = f"HĐKT DÀI HẠN {contract_no}"

    date_line = f"Hôm nay, ngày {date_text}, hai bên cùng thống nhất ký kết hợp đồng này."
    party_a_line = f"BÊN A (Bên thuê dịch vụ): {PARTY_A_NAME}."
    party_b_line = f"BÊN B (Đối tác thực hiện): {entity['company_name']}."
    tax_line = f"Mã số thuế Bên B: {tax_display}." if tax_display else None
    rep_line = f"Người đại diện hợp pháp Bên B: {representative}."
    amount_line = f"Giá trị hợp đồng chính thức: {amount_text}." if amount_text else None

    conflict_note_tex = ""
    if spec.conflicting_field == "contract_value":
        conflict_note_tex = (
            "\\noindent\\textbf{Điều 3. Ghi chú giá trị tạm tính}\\\\"
            "\\noindent Giá trị hợp đồng dự toán ban đầu trong bản đề xuất ngày đầu từng ghi là 320.000.000 đồng. "
            "Chi tiết chốt chính thức xem tại Phụ lục B ở cuối hợp đồng.\\par\\vspace{6pt}"
        )
    elif spec.conflicting_field == "party_b_tax_code":
        other_tax = "0399999888" if tax_code != "0399999888" else "0399999777"
        conflict_note_tex = (
            "\\noindent\\textbf{Điều 3. Ghi chú đối chiếu hồ sơ}\\\\"
            f"\\noindent Hồ sơ đăng ký nhà cung cấp cũ ghi mã số thuế Bên B là {other_tax}, "
            f"khác với mã số thuế {tax_display} tại trang đầu.\\par\\vspace{{6pt}}"
        )
    else:
        conflict_note_tex = (
            "\\noindent\\textbf{Điều 3. Phạm vi công việc tổng quát}\\\\"
            "\\noindent Bên B chịu trách nhiệm khảo sát, triển khai, kiểm thử và chuyển giao toàn bộ giải pháp theo tiêu chuẩn đã thống nhất.\\par\\vspace{6pt}"
        )

    filler_sections = _build_filler_legal_sections(spec.idx)

    # Phụ lục ở trang cuối chứa bảng hạng mục và bảng giá trị / điều khoản thanh toán
    # để kiểm chứng Context Router phải truy hồi được cả trang đầu lẫn trang cuối của file 10-15 trang.
    annex_tex = rf"""
\newpage
\noindent\textbf{{\Large PHỤ LỤC A: DANH MỤC HẠNG MỤC KỸ THUẬT}}\\[6pt]
\begin{{tabularx}}{{\textwidth}}{{|c|X|c|c|}}
\hline
\textbf{{STT}} & \textbf{{Hạng mục công việc}} & \textbf{{Đơn vị}} & \textbf{{Ghi chú}} \\
\hline
1 & Khảo sát và phân tích nghiệp vụ & Gói & Giai đoạn 1 \\
\hline
2 & Thiết kế kiến trúc và cơ sở dữ liệu & Gói & Giai đoạn 1 \\
\hline
3 & Lập trình tích hợp API và kiểm thử & Gói & Giai đoạn 2 \\
\hline
4 & Chuyển giao vận hành và đào tạo & Gói & Giai đoạn 3 \\
\hline
\end{{tabularx}}

\vspace{{14pt}}
\noindent\textbf{{\Large PHỤ LỤC B: TỔNG GIÁ TRỊ VÀ ĐIỀU KHOẢN THANH TOÁN}}\\[6pt]
\begin{{tabularx}}{{\textwidth}}{{|l|X|}}
\hline
\textbf{{Khoản mục}} & \textbf{{Nội dung chính thức}} \\
\hline
Giá trị hợp đồng & {_tex_escape(amount_line) if amount_line else "Chưa xác định"} \\
\hline
Điều khoản thanh toán & {_tex_escape(payment_text)} \\
\hline
\end{{tabularx}}
"""

    content_tex = rf"""
\begin{{center}}
\textbf{{\Large CỘNG HÒA XÃ HỘI CHỦ NGHĨA VIỆT NAM}}\\
\textbf{{Độc lập - Tự do - Hạnh phúc}}\\[8pt]
\textbf{{\Large HỢP ĐỒNG CUNG CẤP GIẢI PHÁP CÔNG NGHỆ DÀI HẠN}}\\
Số: {_tex_escape(contract_no)}
\end{{center}}
\vspace{{6pt}}
\noindent {_tex_escape(date_line)}\par\vspace{{6pt}}

\noindent\textbf{{Điều 1. Thông tin pháp lý các bên}}\\
\begin{{tabularx}}{{\textwidth}}{{|p{{4.5cm}}|X|}}
\hline
\textbf{{Bên A}} & {_tex_escape(party_a_line)} \\
\hline
\textbf{{Bên B}} & {_tex_escape(party_b_line)} \\
\hline
\textbf{{Mã số thuế Bên B}} & {_tex_escape(tax_line) if tax_line else "Chưa cung cấp"} \\
\hline
\textbf{{Người đại diện}} & {_tex_escape(rep_line)} \\
\hline
\end{{tabularx}}
\vspace{{8pt}}

\noindent\textbf{{Điều 2. Đối tượng và thời hạn triển khai}}\\
\noindent Bên A đồng ý thuê Bên B thực hiện cung cấp, tích hợp và bảo trì hệ thống quản lý vận hành doanh nghiệp theo đúng đặc tả kỹ thuật tại Phụ lục A.\par\vspace{{6pt}}

{conflict_note_tex}

{filler_sections}

{annex_tex}
"""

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
\cfoot{{Hợp đồng mẫu dài - Lưu hành nội bộ}}
\renewcommand{{\headrulewidth}}{{0.4pt}}
\begin{{document}}
{content_tex}
\end{{document}}
"""

    expected_error_map = {
        "CLEAN": [],
        "WRONG_TAX_CODE": ["IDENTITY_MISMATCH"],
        "WRONG_REPRESENTATIVE": ["IDENTITY_MISMATCH"],
        "OVER_LIMIT": ["VALUE_OVER_LIMIT"],
        "UNKNOWN_ENTITY": ["ENTITY_NOT_FOUND"],
        "MISSING_FIELD": ["NEEDS_HUMAN_REVIEW"],
        "INTERNAL_CONFLICT": ["INTERNAL_CONFLICT"],
    }
    expected_overall_map = {
        "CLEAN": "CLEAN",
        "WRONG_TAX_CODE": "DISCREPANCY_FOUND",
        "WRONG_REPRESENTATIVE": "DISCREPANCY_FOUND",
        "OVER_LIMIT": "DISCREPANCY_FOUND",
        "UNKNOWN_ENTITY": "DISCREPANCY_FOUND",
        "MISSING_FIELD": "NEEDS_REVIEW",
        "INTERNAL_CONFLICT": "NEEDS_REVIEW",
    }

    file_name = f"long_{spec.idx:03d}.pdf"
    truth = {
        "file": file_name,
        "template": spec.template,
        "scenario": spec.scenario,
        "conflicting_field": spec.conflicting_field,
        "fields": {
            "party_a_name": PARTY_A_NAME,
            "party_b_name": entity["company_name"],
            "party_b_tax_code": tax_code,
            "party_b_legal_representative": representative,
            "contract_value": value,
            "effective_date": d.isoformat(),
            "payment_terms": payment_text,
        },
        "gold_quotes": {
            "party_a_name": party_a_line,
            "party_b_name": party_b_line,
            "party_b_tax_code": tax_line,
            "party_b_legal_representative": rep_line,
            "contract_value": amount_line,
            "effective_date": date_line,
            "payment_terms": payment_text,
        },
        "expected_overall_result": expected_overall_map[spec.scenario],
        "expected_audit_error_types": expected_error_map[spec.scenario],
    }
    return tex_source, truth


def main() -> None:
    tectonic = find_tectonic_bin()
    LONG_CONTRACTS_DIR.mkdir(parents=True, exist_ok=True)
    LONG_GT_DIR.mkdir(parents=True, exist_ok=True)
    LONG_LATEX_DIR.mkdir(parents=True, exist_ok=True)

    verifier = CitationVerifier(threshold=85)
    router = HybridContextRouter()

    for spec in LONG_SPECS:
        tex_source, truth = build_long_test_case(spec)
        stem = Path(truth["file"]).stem
        tex_path = LONG_LATEX_DIR / f"{stem}.tex"
        pdf_path = LONG_CONTRACTS_DIR / truth["file"]
        gt_path = LONG_GT_DIR / f"{truth['file']}.json"

        tex_path.write_text(tex_source, encoding="utf-8")
        proc = subprocess.run(
            [str(tectonic), "--outdir", str(LONG_CONTRACTS_DIR), str(tex_path)],
            capture_output=True,
            text=True,
            check=False,
        )
        if proc.returncode != 0:
            raise RuntimeError(f"Biên dịch LaTeX thất bại cho {tex_path.name}: {proc.stderr}")

        with pdfplumber.open(pdf_path) as pdf:
            page_count = len(pdf.pages)

        chunks = parse_document(pdf_path)
        full_tokens = sum(estimate_tokens(str(ch["text"])) for ch in chunks)

        payload = {}
        for name in EXTRACTION_FIELD_NAMES:
            val = truth["fields"][name]
            q = truth["gold_quotes"][name]
            if val is not None and name == "contract_value":
                val = f"{int(val):,}".replace(",", ".") + " đồng"
            payload[name] = ExtractedField(
                value=str(val) if (val is not None and q) else None,
                quote=q if val is not None else None,
            )
        verified = verifier.verify(RawExtraction(**payload), chunks)
        bad = [vf for vf in verified if vf.value is not None and vf.status != FieldStatus.VERIFIED]
        if bad:
            raise RuntimeError(f"Gold quote lỗi ở {truth['file']}: {[(v.name, v.status) for v in bad]}")

        p_ctx, t_ctx = router.route_both(chunks)
        hits, total, per_field = compute_retrieval_recall(
            chunks, p_ctx.selected_chunk_ids, t_ctx.selected_chunk_ids, truth["gold_quotes"]
        )
        truth["page_count"] = page_count
        truth["estimated_tokens"] = full_tokens
        gt_path.write_text(json.dumps(truth, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        print(
            f"{truth['file']}: {page_count} trang, ~{full_tokens} tokens, "
            f"router_recall={hits}/{total}, party_red={p_ctx.reduction_pct}%, terms_red={t_ctx.reduction_pct}%"
        )


if __name__ == "__main__":
    main()
