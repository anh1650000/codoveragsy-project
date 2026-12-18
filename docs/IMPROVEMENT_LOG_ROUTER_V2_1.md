# Nhật ký Cải tiến Kỹ thuật — Nâng cấp Bộ định tuyến Ngữ cảnh BM25 & Prompt Đa miền (V2.1)

- **Ngày thực hiện:** 18/12/2026
- **Phạm vi thay đổi:** `app/retrieval/context_router.py`, `app/llm/prompts.py`, `tests/test_context_router.py`
- **Kiểm thử tự động:** `96 passed in 21.18s` (tăng từ 94 lên 96 bài test, 0 lỗi)

---

## 1. Bối cảnh và Hiện tượng lỗi phát hiện trên hợp đồng thực tế

Khi kiểm thử mở rộng bằng các tệp PDF thực tế dài nhiều trang tải từ nguồn tài liệu ngoài (Studocu), hệ thống ghi nhận tình trạng trích xuất thiếu nghiêm trọng dù văn bản gốc có đầy đủ thông tin:

| Hợp đồng kiểm thử | Quy mô văn bản | Kết quả trước khi vá | Thực tế có trong PDF |
| :--- | :---: | :--- | :--- |
| **#11** — *Hợp đồng Vận chuyển Sầu Riêng (`KT306H.pdf`)* | 360 chunks (`11.353` token) | Agent Định danh trích **`0/4` trường** (`party_a`, `party_b`, `MST`, `đại diện` đều `NOT_PRESENT`). | Đủ 100% ở **Trang 4** (`cid=48..66`): Bên A `CÔNG TY XUẤT KHẨU SẦU RIÊNG ORGANICECO`, Bên B `CÔNG TY TNHH ĐẦU TƯ XNK VẬN TẢI HOÀNG MINH`, Đại diện `Trần Vang Phủ`, MST `0292798020`. |
| **#12** — *Hợp đồng Bảo hiểm Nhân thọ MB Ageas Life* | 804 chunks (`31.302` token) | `contract_value` và `payment_terms` đều **`NOT_PRESENT`** (`terms` chỉ lấy được `10/804` chunks). | Đủ ở **Trang 3–4 & 7**: `Định kỳ đóng phí : Hàng Năm` (`cid=37`), `Tổng Phí bảo hiểm Hợp đồng (đồng) : 10.000.000` (`cid=38`), `Số tiền bảo hiểm (đồng): 300.000.000` (`cid=67`). |

---

## 2. Phân tích nguyên nhân gốc (Root Cause)

Kiểm tra trực tiếp nhật ký vết (`trace_log`) và tập chunk đầu ra của bộ định tuyến BM25 cho thấy **nguyên nhân không nằm ở mô hình ngôn ngữ (LLM)** mà nằm ở **Bộ định tuyến ngữ cảnh BM25 (`app/retrieval/context_router.py`)** đã loại bỏ các trang chứa đáp án trước khi đưa vào LLM:

1. **Câu điều khoản nghĩa vụ chiếm chỗ dòng khai báo định danh:** Trong hợp đồng dài, hàng chục câu nghĩa vụ nhắc đồng thời cả `"Bên A"` và `"Bên B"` được cộng dồn điểm từ khóa (`3.5 + 4.5 = 8.0`), thắng áp đảo các dòng khai báo thực sự chỉ nhắc một bên (`"Bên A: ..."` `3.5`, `"Bên B: ..."` `4.5`) hoặc các dòng `"Đại diện ông(bà) : ..."` chưa có trong cụm từ khóa cũ.
2. **Tài liệu có nhiều trang bìa / mục lục mở đầu:** Với hợp đồng bài tập hoặc hồ sơ có 2–4 trang bìa/mục lục, phần khai báo Bên A/Bên B bị đẩy sang Trang 4 (`cid=48..66`), rơi ra ngoài cửa sổ đầu tài liệu cũ (`early_window = 18`) nên mất điểm ưu tiên vị trí.
3. **Các đoạn quy tắc chung siêu dài nuốt hết ngân sách `1.800` token:** Trên hợp đồng bảo hiểm dài 30–40 trang, chỉ 8–10 đoạn định nghĩa/quy tắc chung dài (~180 token/đoạn) lặp nhiều từ `"thanh toán"`, `"giá trị"`, `"ngày"` đã chiếm sạch toàn bộ ngân sách `1.800` token của nhóm điều khoản (`terms`), đẩy văng các dòng ngắn chứa con số tiền thực tế.
4. **Thiếu cơ chế bảo đảm hạn mức theo từng nhóm tín hiệu con & từ vựng đa miền:** Một loại điều khoản xuất hiện lặp nhiều có thể lấn át hai loại còn lại (tiền tệ vs ngày hiệu lực vs định kỳ thanh toán), đồng thời bộ từ khóa cũ thiên về hợp đồng mua bán/dịch vụ mà chưa phủ tốt hợp đồng bảo hiểm, tín dụng, vận chuyển, gia công, ủy quyền.

---

## 3. Các cải tiến tổng quát đã triển khai

### 3.1. Nâng cấp Bộ định tuyến Ngữ cảnh (`app/retrieval/context_router.py`)
- **Phân biệt cấu trúc dòng khai báo với câu điều khoản dài:** Bổ sung nhận diện dòng khai báo thực sự (bắt đầu bằng `Bên A:`, `Bên B:`, `Bên mua bảo hiểm`, `Doanh nghiệp bảo hiểm`, `Bên ủy quyền`...), dòng mã số thuế/CCCD đi kèm chuỗi `8–13` chữ số, và dòng đại diện (`Đại diện ông(bà) :`, `Người đại diện :`, `Chức vụ :`). Đồng thời trừ điểm nhẹ (`-3.5`) các câu nghĩa vụ dài (> 65 ký tự) nhắc cả Bên A lẫn Bên B mà không phải dòng khai báo.
- **Neo và mở rộng khối khai báo ở bất kỳ trang nào:** Khi phát hiện dòng neo khai báo Bên A/Bên B ở bất kỳ vị trí nào trong tài liệu (kể cả sau nhiều trang bìa/mục lục), tự động mở rộng lấy thêm tối đa `8` dòng ngắn (`<= 75` token/dòng) ngay phía dưới để giữ trọn tên, địa chỉ, đại diện, chức vụ và MST/CCCD.
- **Chống tràn ngân sách bởi chunk siêu dài & thưởng mật độ số liệu:**
  - Áp trần mềm cho mỗi chunk đơn lẻ tối đa `25%` ngân sách token (`_MAX_SINGLE_CHUNK_BUDGET_RATIO = 0.25`) để tránh 1 đoạn dài đẩy mất nhiều dòng ngắn quan trọng.
  - Phạt nhẹ các đoạn quy tắc chung > `150` token không có con số tiền/ngày cụ thể; thưởng mạnh cho các dòng chứa số tiền tệ thực, mốc ngày hiệu lực thực và định kỳ/phương thức thanh toán.
  - Mở rộng từ vựng nghiệp vụ sang các nhóm hợp đồng **bảo hiểm, tín dụng, vận chuyển, thuê tài sản, gia công, ủy quyền**.
- **Bảo đảm hạn mức bao phủ tín hiệu con (Sub-signal Quota):** Trước khi lấp đầy ngân sách bằng top-K chung, ưu tiên giữ trước tối đa `8` ứng viên khai báo cho nhóm Định danh, và giữ tách biệt `4` ứng viên tiền tệ + `3` ứng viên ngày tháng + `3` ứng viên thanh toán/đóng phí cho nhóm Điều khoản.

### 3.2. Mở rộng hướng dẫn trích xuất đa miền (`app/llm/prompts.py`)
- Cập nhật ngắn gọn các chỉ dẫn trích xuất (giữ nguyên độ dài gọn cho GPU 4 GB VRAM) để nhận diện đồng nhất các nhãn thực tế như `"Bên mua bảo hiểm"`, `"Doanh nghiệp bảo hiểm"`, `"Đại diện ông(bà): ..."`, `"Tổng giá trị hàng hóa"`, `"Tổng phí bảo hiểm / Số tiền bảo hiểm"`, `"Giá thuê / Giá cước"`, `"Định kỳ đóng phí"`.

### 3.3. Bổ sung kiểm thử hồi quy tổng quát (`tests/test_context_router.py`)
- `test_party_router_survives_cover_pages_and_body_obligation_noise`: kiểm chứng tài liệu có 45 chunk trang bìa/mục lục + 60 câu nghĩa vụ nhắc cả Bên A/Bên B/MST vẫn giữ đủ 100% khối khai báo ở Trang 4.
- `test_terms_router_survives_oversized_insurance_glossary_and_preserves_subsignals`: kiểm chứng hợp đồng bảo hiểm dài với 45 đoạn định nghĩa lớn vẫn bảo toàn đủ số tiền bảo hiểm, tổng phí, ngày hiệu lực và định kỳ đóng phí trong giới hạn `1.800` token.

---

## 4. Kết quả kiểm chứng Trước vs. Sau khi vá

| Đối tượng kiểm chứng | Trước khi vá (V2.0) | Sau khi vá (V2.1) |
| :--- | :--- | :--- |
| **Hợp đồng #11 (Sầu Riêng, 360 chunks / `11.353` tok)** | **0/7** dòng khai báo Trang 4 lọt vào `party` (`cid=48..66` bị loại sạch) | **7/7 (100%)** dòng khai báo Trang 4 lọt vào `party` (`1.799` tok, giảm `84,15%`); điều khoản thanh toán nằm trong `terms` (`1.483` tok, giảm `86,94%`). |
| **Hợp đồng #12 (MB Ageas Life, 804 chunks / `31.302` tok)** | **0/4** dòng số tiền & định kỳ đóng phí Trang 3–4 lọt vào `terms` | **4/4 (100%)** dòng trọng yếu (`cid=37, 38, 67, 68`: Định kỳ Hàng Năm, Tổng Phí 10 triệu, Số tiền BH 300 triệu, Phí định kỳ 9,386 triệu) lọt vào `terms` (`1.799` tok, giảm `94,25%`). |
| **Bộ kiểm thử tự động (`pytest`)** | `94 passed` | **`96 passed in 21.18s`** (`0` lỗi, không phá vỡ bất kỳ test cũ nào). |

---

## 5. Đoạn tóm tắt sẵn (văn phong báo cáo, không dùng tên biến/hàm thô)

> Trong quá trình kiểm thử mở rộng trên các hợp đồng thực tế có cấu trúc phức tạp (như hợp đồng vận chuyển dài 11.353 token có 3 trang bìa/mục lục mở đầu và hợp đồng bảo hiểm nhân thọ dài 31.302 token), hệ thống từng ghi nhận hiện tượng bỏ sót thông tin do bộ định tuyến ngữ cảnh BM25 bị nhiễu bởi các câu điều khoản nghĩa vụ dài hoặc các đoạn định nghĩa chung chiếm hết ngân sách token. Nhóm thực hiện đã nâng cấp bộ định tuyến theo hướng tổng quát hóa: phân biệt cấu trúc dòng khai báo định danh với câu điều khoản nghĩa vụ dài, mở rộng neo nhận diện khối thông tin hai bên ở bất kỳ trang nào, giới hạn trần bộ nhớ cho từng đoạn đơn lẻ, bổ sung cơ chế bảo đảm hạn mức riêng cho từng tín hiệu con (tiền tệ, ngày hiệu lực, phương thức/định kỳ thanh toán) và mở rộng từ khóa sang các hợp đồng bảo hiểm, tín dụng, vận chuyển, gia công. Sau cải tiến, độ phủ truy xuất các dòng mục tiêu trên cả hai hợp đồng phức tạp tăng từ 0% lên 100% trong giới hạn an toàn dưới 1.800 token mỗi tác tử, đồng thời toàn bộ 96 bài kiểm thử tự động đều vượt qua hoàn toàn.
