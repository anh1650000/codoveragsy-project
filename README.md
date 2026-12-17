# Hệ thống Agent Kiểm chứng & Đối soát Hợp đồng

> **Tự động đọc hợp đồng PDF/DOCX, trích xuất thông tin kèm dẫn chứng nguyên văn, kiểm chứng chống AI bịa số liệu (hallucination) bằng code thuần, và đối soát tự động với cơ sở dữ liệu đối tác.**

[![Python 3.11+](https://img.shields.io/badge/Python-3.11%2B-3776AB?logo=python&logoColor=white)](https://www.python.org/)
[![FastAPI](https://img.shields.io/badge/FastAPI-Async-009688?logo=fastapi&logoColor=white)](https://fastapi.tiangolo.com/)
[![LangGraph](https://img.shields.io/badge/LangGraph-Agent_Workflow-1C3C3C)](https://www.langchain.com/langgraph)
[![PostgreSQL 16](https://img.shields.io/badge/PostgreSQL-16-4169E1?logo=postgresql&logoColor=white)](https://www.postgresql.org/)
[![Ollama](https://img.shields.io/badge/Ollama-Local_LLM_4GB_VRAM-000000)](https://ollama.com/)
[![License: MIT](https://img.shields.io/badge/License-MIT-green.svg)](#giấy-phép)

---

## 1. Bài toán & Giá trị cốt lõi

Khi tiếp nhận hợp đồng từ đối tác (tệp PDF hoặc Word), nhân sự thường phải đọc thủ công để kiểm tra lại mã số thuế, người đại diện, giá trị hợp đồng và đối chiếu với danh sách đối tác đã phê duyệt trong hệ thống. Nếu dùng AI (LLM) đọc thẳng rồi kết luận, AI rất dễ mắc **ảo giác** — tự điền thông tin không có trong hợp đồng hoặc đọc nhầm số tiền/mã số thuế, đặc biệt khi dùng các mô hình nhỏ chạy nội bộ (4B tham số) hoặc khi hợp đồng dài hơn giới hạn bộ nhớ ngữ cảnh.

Hệ thống này giải quyết bài toán trên theo nguyên tắc tách biệt vai trò rõ ràng:

- **Đầu vào:** Tệp hợp đồng `.pdf` (có lớp văn bản) hoặc `.docx`, không giới hạn độ dài trang.
- **Nguyên tắc kiểm soát:** AI **chỉ làm nhiệm vụ trích xuất** thông tin kèm **đoạn văn nguyên văn (quote)** làm bằng chứng. Toàn bộ việc kiểm chứng bằng chứng, phát hiện mâu thuẫn nội tại và đối soát với cơ sở dữ liệu đều do **code Python thuần thực hiện** — tuyệt đối không dùng AI để tự chấm bài cho AI.
- **Đầu ra:** Báo cáo thẩm định minh bạch gồm 7 trường thông tin đã xác minh, vị trí trang và vùng chữ bôi sáng (highlight) ngay trong ngữ cảnh gốc, các cảnh báo sai lệch/mâu thuẫn cụ thể và trạng thái kết luận cuối cùng (`CLEAN`, `NEEDS_REVIEW`, `DISCREPANCY_FOUND`).

### Hệ thống kiểm tra những gì?

<details open>
<summary><b>7 trường thông tin được trích xuất & xác thực</b></summary>

| Trường thông tin | Ý nghĩa nghiệp vụ | Bắt buộc? | Cách kiểm chứng bằng chứng |
| :--- | :--- | :---: | :--- |
| **Tên Bên A** | Tên công ty của mình (bên giao/nhận chuẩn) | Tùy chọn | Chuẩn hóa tên doanh nghiệp (`TNHH`, `CP`...) và so khớp trong đoạn trích |
| **Tên Bên B** | Tên đối tác cần thẩm định | **Bắt buộc** | Chuẩn hóa tên doanh nghiệp và đối chiếu chéo với hệ thống |
| **Mã số thuế Bên B** | Mã số thuế (hoặc CCCD) định danh đối tác | **Bắt buộc** | Tách riêng dãy chữ số (bỏ hậu tố chi nhánh) và kiểm tra xuất hiện đúng trong đoạn trích |
| **Người đại diện Bên B** | Họ tên người đại diện ký kết của đối tác | Tùy chọn | Chuẩn hóa chữ hoa/thường và so khớp với hồ sơ đối tác |
| **Giá trị hợp đồng** | Tổng số tiền hoặc hạn mức giao dịch (VNĐ) | **Bắt buộc** | Quy đổi chữ/số (`tỷ`, `triệu`, `VNĐ`) về số nguyên và kiểm tra khớp chính xác |
| **Ngày hiệu lực** | Thời điểm hợp đồng bắt đầu có hiệu lực | Tùy chọn | Chuẩn hóa nhiều định dạng ngày Việt Nam về chuẩn chung và đối chiếu trong đoạn trích |
| **Điều khoản thanh toán** | Tỷ lệ tạm ứng, thời hạn thanh toán, số ngày/đợt | Tùy chọn | Bắt buộc các con số, tỷ lệ `%` và đơn vị thời gian phải xuất hiện đúng trong đoạn trích |

</details>

<details open>
<summary><b>5 loại cảnh báo và 3 mức kết luận đầu ra</b></summary>

| Loại cảnh báo | Ý nghĩa | Dẫn tới mức kết luận |
| :--- | :--- | :---: |
| **Không tìm thấy đối tác** (`ENTITY_NOT_FOUND`) | Cả mã số thuế lẫn tên Bên B đều chưa có trong cơ sở dữ liệu đối tác | `DISCREPANCY_FOUND` |
| **Sai lệch định danh** (`IDENTITY_MISMATCH`) | Mã số thuế, tên công ty hoặc người đại diện không khớp hồ sơ đã lưu | `DISCREPANCY_FOUND` |
| **Vượt hạn mức** (`VALUE_OVER_LIMIT`) | Giá trị hợp đồng vượt quá hạn mức giao dịch tối đa cho phép của đối tác | `DISCREPANCY_FOUND` |
| **Mâu thuẫn nội tại** (`INTERNAL_CONFLICT`) | Ngay trong cùng một hợp đồng có hai điều khoản ghi giá trị, MST hoặc ngày hiệu lực khác nhau | `NEEDS_REVIEW` |
| **Cần người kiểm tra lại** (`NEEDS_HUMAN_REVIEW`) | Thiếu trường bắt buộc, hoặc AI trích xuất sai/bịa dẫn chứng dù đã thử lại tối đa số lượt | `NEEDS_REVIEW` |

> Nếu toàn bộ thông tin bắt buộc đều được xác minh hợp lệ, không có mâu thuẫn nội tại và khớp hoàn toàn với dữ liệu đối tác trong PostgreSQL, hợp đồng được kết luận **`CLEAN`** (Sạch).

</details>

---

## 2. Kiến trúc & Cách hoạt động

Hệ thống được tổ chức như một dây chuyền kiểm toán tự động gồm 6 công đoạn nối tiếp nhau. Để chạy mượt mà trên phần cứng giới hạn (GPU 4 GB VRAM, cửa sổ ngữ cảnh 4096 token), hệ thống **lọc đúng đoạn văn liên quan trước khi gửi cho AI** và **chia việc trích xuất cho 2 tác vụ nối tiếp** (tác vụ 1 đọc thông tin định danh các bên, tác vụ 2 đọc điều khoản tài chính/thời gian) thay vì nhồi toàn bộ hợp đồng vào một lần gọi.

```mermaid
flowchart LR
    A["1. Đọc tài liệu<br/>(PDF / DOCX + Bảng)"] --> B["2. Lọc ngữ cảnh<br/>(BM25 + Từ khóa)"]
    B --> C["3. AI Trích xuất tuần tự<br/>(Định danh -> Điều khoản)"]
    C --> D{"4. Kiểm chứng code thuần<br/>(Bằng chứng + Mâu thuẫn)"}
    D -- "Trích sai / Thiếu bằng chứng" --> E["5. Hỏi lại đúng phần sai<br/>(Tối đa MAX_RETRIES)"]
    E --> D
    D -- "Đạt hoặc Hết lượt" --> F["6. Đối soát PostgreSQL<br/>& Xuất báo cáo Highlight"]
```

### Quy trình xử lý 6 bước (Làm gì & Vì sao)

1. **Đọc tài liệu giữ nguyên cấu trúc bảng:**
   - *Làm gì:* Đọc từng đoạn văn bản lẫn bảng biểu trong file `.docx` và `.pdf` theo đúng thứ tự xuất hiện; tự động loại bỏ các dòng tiêu đề/chân trang lặp lại giữa các trang trên tài liệu dài, đồng thời ghi nhớ số trang và loại khối (`đoạn văn` hay `bảng biểu`).
   - *Vì sao:* Nhiều hợp đồng thực tế đặt tên công ty, mã số thuế hoặc bảng giá trong khung bảng. Nếu chỉ đọc văn bản thô sẽ bị mất dữ liệu, còn giữ nguyên tiêu đề lặp sẽ làm nhiễu tìm kiếm.
2. **Lọc đoạn văn liên quan bằng công cụ tìm kiếm nhẹ (không tốn VRAM):**
   - *Làm gì:* Đánh điểm các đoạn văn theo thuật toán khớp từ khóa truyền thống (BM25 kết hợp từ khóa pháp lý đặc trưng) để chọn ra đúng những đoạn liên quan tới thông tin các bên và những đoạn liên quan tới giá trị/thanh toán, kèm thêm 1 đoạn liền trước và liền sau để không đứt mạch nghĩa.
   - *Vì sao:* Hợp đồng dài 10–15 trang (~6.000–19.000 token) sẽ làm tràn bộ nhớ ngữ cảnh 4096 token của mô hình nhỏ. Bước lọc giúp cắt hơn 90% phần chữ dư thừa mà vẫn giữ đủ thông tin cần đọc.
3. **AI trích xuất tuần tự 2 phần nối tiếp:**
   - *Làm gì:* Chạy lần lượt hai yêu cầu nhỏ trên cùng một mô hình AI: lượt 1 chỉ tìm thông tin định danh (Bên A, Bên B, MST, Người đại diện), lượt 2 chỉ tìm điều khoản (Giá trị, Ngày hiệu lực, Thanh toán), sau đó gộp kết quả lại với quy tắc phần nào chỉ được ghi đúng các trường thuộc quyền của mình.
   - *Vì sao:* Chạy nối tiếp không gây tranh chấp VRAM trên GPU 4 GB, đồng thời giảm độ phức tạp của câu lệnh giúp mô hình 4B tập trung chính xác hơn vào từng nhóm thông tin.
4. **Kiểm chứng bằng chứng & Phát hiện mâu thuẫn nội tại (100% code thuần):**
   - *Làm gì:* Kiểm tra xem câu trích dẫn mà AI đưa ra có thực sự nằm trong tài liệu gốc hay không, giá trị trích xuất có khớp cả trong đoạn tài liệu gốc lẫn trong câu AI trích dẫn (chặn trường hợp AI cắt cụt câu trích dẫn để lách kiểm tra), và kiểm tra xem các con số/tỷ lệ `%` trong điều khoản thanh toán có chính xác tuyệt đối không. Song song, quét toàn văn xem cùng một hợp đồng có ghi hai mức tiền, hai mã số thuế hoặc hai ngày hiệu lực khác nhau ở các điều khoản khác nhau hay không.
   - *Vì sao:* Đây là hàng rào chống ảo giác quan trọng nhất. Nếu đoạn bằng chứng đạt chuẩn, hệ thống mới tính ra **số trang thực tế** và **vị trí từ đầu–cuối** để bôi sáng trên giao diện (tuyệt đối không tin số trang do AI tự đoán).
5. **Thử lại có mục tiêu (Targeted Retry):**
   - *Làm gì:* Nếu trường nào bị gắn lỗi bằng chứng chưa khớp hoặc thiếu trích dẫn, hệ thống chỉ gửi yêu cầu hỏi lại **đúng tác vụ phụ trách trường đó**, nói rõ lỗi gặp phải và nhắc AI trả về trống (`null`) nếu tài liệu thực sự không có. Lặp tối đa theo cấu hình (`MAX_RETRIES`, mặc định 2 lần).
   - *Vì sao:* Không cần chạy lại cả hợp đồng tốn thời gian, đồng thời tránh hiện tượng AI "cố bịa cho có" khi thông tin thực sự bị khuyết.
6. **Đối soát cơ sở dữ liệu & Lưu vết báo cáo:**
   - *Làm gì:* Chỉ sử dụng những trường **đã vượt qua bước kiểm chứng** để tra cứu trong bảng đối tác PostgreSQL (theo mã số thuế, sau đó đối chiếu tên, người đại diện và hạn mức hợp đồng). Nếu một trường bắt buộc không xác minh được sau khi hết lượt thử lại, hệ thống chuyển sang cảnh báo cần người xem lại thay vì kết luận liều. Toàn bộ lịch sử xử lý từng bước được lưu lại để phục vụ tra cứu và giải trình.

### Các thành phần chính trong mã nguồn

| Thành phần | Vai trò chính (người dùng cần biết) | Thư mục / Tệp mã nguồn |
| :--- | :--- | :--- |
| **Đọc tài liệu PDF & Word** | Trích đoạn văn, bảng biểu theo thứ tự, lọc đầu/chân trang lặp | [`app/parsing/document_parser.py`](app/parsing/document_parser.py) |
| **Bộ lọc ngữ cảnh BM25** | Chọn lọc đúng đoạn văn cần đọc cho từng nhóm trường, giới hạn kích thước nhắc lệnh | [`app/retrieval/context_router.py`](app/retrieval/context_router.py) |
| **Trích xuất bằng AI** | Giao tiếp chuẩn OpenAI (hỗ trợ Ollama nội bộ & Gemini API), tự động sửa lỗi định dạng JSON | [`app/llm/client.py`](app/llm/client.py), [`app/extraction/extractor.py`](app/extraction/extractor.py) |
| **Kiểm chứng trích dẫn** | Chuẩn hóa tiền/ngày/MST/tên công ty, so khớp bằng chứng, chống cắt cụt câu và tính vị trí từ để bôi sáng | [`app/guardrails/normalizers.py`](app/guardrails/normalizers.py), [`app/guardrails/citation_verifier.py`](app/guardrails/citation_verifier.py) |
| **Phát hiện mâu thuẫn nội tại** | Quét chéo nhiều đoạn văn để bắt lỗi cùng một hợp đồng ghi hai giá trị mâu thuẫn | [`app/guardrails/conflict_detector.py`](app/guardrails/conflict_detector.py) |
| **Bộ đối soát cơ sở dữ liệu** | So khớp thông tin đã xác minh với bảng đối tác trong PostgreSQL và sinh cảnh báo | [`app/reconciliation/engine.py`](app/reconciliation/engine.py) |
| **Điều phối luồng Agent** | Kết nối các bước đọc → lọc → trích → kiểm → thử lại → đối soát bằng đồ thị trạng thái | [`app/agent/graph.py`](app/agent/graph.py), [`app/agent/nodes.py`](app/agent/nodes.py) |
| **API Backend & Database** | Tiếp nhận file, chạy xử lý nền bất đồng bộ, lưu vết kết quả vào PostgreSQL | [`app/api/routes.py`](app/api/routes.py), [`app/db/models.py`](app/db/models.py) |
| **Giao diện web Streamlit** | Tải lên hợp đồng, xem bảng trường thông tin, highlight ngữ cảnh trích dẫn và lịch sử chạy | [`ui/streamlit_app.py`](ui/streamlit_app.py), [`ui/formatters.py`](ui/formatters.py) |

---

## 3. Hướng dẫn cài đặt & Chạy thực tế

### Yêu cầu chuẩn bị

- **Docker Desktop** (khuyên dùng để khởi chạy trọn bộ PostgreSQL + Backend + Giao diện web chỉ với một lệnh).
- **LLM Backend:**
  - *Chạy nội bộ (Local, miễn phí):* Cài [Ollama](https://ollama.com/) trên máy và tải sẵn mô hình `ollama pull frob/qwen3.5-instruct:4b` (hoặc `qwen3.5:4b`). Khuyến nghị GPU từ 4 GB VRAM trở lên.
  - *Chạy qua API đám mây (tùy chọn):* Có thể cấu hình trực tiếp API tương thích OpenAI (ví dụ Gemini API) trong tệp `.env` nếu không muốn chạy mô hình trên máy.
- *Nếu chạy chế độ phát triển cục bộ (không dùng Docker cho API/UI):* Python 3.11+ và một phiên bản PostgreSQL 16.

### Cách 1: Khởi chạy nhanh toàn bộ bằng Docker Compose (Khuyên dùng)

**Bước 1:** Sao chép mã nguồn và tạo tệp cấu hình môi trường:

```bash
git clone https://github.com/anh1650000/codoveragsy-project.git
cd codoveragsy-project
cp .env.example .env
```

*(Trên Windows PowerShell dùng `Copy-Item .env.example .env`)*

**Bước 2:** Kiểm tra Ollama đã bật trên máy chủ (hoặc bỏ qua nếu bạn dùng tùy chọn container Ollama ở Bước 3):

```bash
ollama pull frob/qwen3.5-instruct:4b
```

**Bước 3:** Dựng toàn bộ dịch vụ (`postgres`, tự động nạp dữ liệu đối tác mẫu `db-init`, `api` và giao diện `ui`):

```bash
docker compose up --build
```

> **Lưu ý:** Nếu bạn không cài sẵn Ollama trên máy chính mà muốn Docker chạy luôn dịch vụ Ollama trong container, hãy sửa `DOCKER_LLM_BASE_URL=http://ollama:11434/v1` trong `.env` và chạy:
> `docker compose --profile ollama up --build`

**Bước 4:** Truy cập hệ thống:
- **Giao diện người dùng (Streamlit):** `http://localhost:8501`
- **Tài liệu API tương tác (Swagger UI):** `http://localhost:8000/docs`
- **Kiểm tra trạng thái dịch vụ:** `http://localhost:8000/api/v1/healthz`

<details>
<summary><b>Hướng dẫn thao tác nhanh trên giao diện Streamlit</b></summary>

1. Mở trình duyệt tại `http://localhost:8501`.
2. Chọn tệp hợp đồng `.pdf` hoặc `.docx` (có thể thử ngay với các file mẫu trong `data/contracts/` hoặc `data/test_long/`) và bấm tải lên.
3. Nhấn bắt đầu kiểm toán; giao diện sẽ tự động cập nhật tiến trình chạy nền từ API.
4. Xem kết luận tổng quát (`CLEAN`, `NEEDS_REVIEW`, hoặc `DISCREPANCY_FOUND`), bảng chi tiết 7 trường thông tin kèm trạng thái xác minh, danh sách cảnh báo sai lệch/mâu thuẫn và bấm mở rộng **ngữ cảnh dẫn chứng được bôi sáng vàng** cùng số trang và vị trí từ.
5. Bật tùy chọn hiển thị vết xử lý ở thanh bên để theo dõi từng bước quyết định của Agent.

</details>

### Cách 2: Gọi trực tiếp qua REST API

| Phương thức | Đường dẫn | Chức năng | Mã phản hồi chính |
| :--- | :--- | :--- | :--- |
| `POST` | `/api/v1/contracts/upload` | Tải tệp `.pdf` hoặc `.docx` (multipart form), kiểm tra định dạng & dung lượng | `201` (trả `contract_id`), `415` (sai định dạng), `413` (quá lớn) |
| `POST` | `/api/v1/audit/process/{contract_id}` | Kích hoạt dây chuyền kiểm toán chạy nền | `202` (`PROCESSING`), `404` (không thấy ID), `503` (mất kết nối AI) |
| `GET` | `/api/v1/audit/result/{contract_id}` | Lấy trạng thái, trường đã kiểm chứng và cảnh báo (thêm `?include_trace=true` để lấy nhật ký) | `200`, `404` |
| `GET` | `/api/v1/healthz` | Kiểm tra tình trạng hoạt động của API và kết nối PostgreSQL | `200` |

<details>
<summary><b>Ví dụ gọi API bằng curl & mẫu JSON kết quả rút gọn</b></summary>

```bash
# 1. Tải hợp đồng lên
curl -X POST http://localhost:8000/api/v1/contracts/upload \
  -F "file=@data/contracts/hd_001.pdf"

# 2. Chạy kiểm toán (giả sử contract_id nhận được là 1)
curl -X POST http://localhost:8000/api/v1/audit/process/1

# 3. Xem kết quả kèm vết xử lý
curl "http://localhost:8000/api/v1/audit/result/1?include_trace=true"
```

Mẫu phản hồi khi hoàn tất (`status: "DONE"`):

```json
{
  "contract_id": 1,
  "status": "DONE",
  "overall_result": "DISCREPANCY_FOUND",
  "retry_count": 0,
  "fields": [
    {
      "name": "party_b_tax_code",
      "value": "0312345678",
      "quote": "Mã số thuế: 0312345678",
      "status": "VERIFIED",
      "match_score": 100.0,
      "page": 1,
      "chunk_id": 3,
      "token_start": 42,
      "token_end": 46
    }
  ],
  "audit_items": [
    {
      "error_type": "VALUE_OVER_LIMIT",
      "field_name": "contract_value",
      "extracted_value": "2000000000",
      "expected_value": "1000000000",
      "detail": "Giá trị hợp đồng vượt hạn mức tối đa của đối tác"
    }
  ]
}
```

</details>

### Cách 3: Chạy phát triển cục bộ (CLI không cần giao diện)

Thích hợp để kiểm thử nhanh dây chuyền Agent hoặc chạy bộ test tự động trên máy:

```bash
# 1. Tạo môi trường ảo và cài thư viện
python -m venv .venv
# Windows: .venv\Scripts\activate  |  Linux/macOS: source .venv/bin/activate
pip install -r requirements.txt -r requirements-ui.txt

# 2. Chạy toàn bộ 87 unit/integration tests
pytest -q

# 3. Chạy thử toàn bộ dây chuyền trên 1 file hợp đồng mẫu (không cần bật API/UI)
python scripts/run_graph.py data/contracts/hd_001.pdf

# 4. Hoặc chạy bài kiểm tra đầu-cuối (kèm ghi PostgreSQL) khi API đang bật
python scripts/smoke_test.py --file data/contracts/hd_001.pdf
```

### Cấu hình môi trường (`.env`)

Sao chép từ [`.env.example`](.env.example). Các nhóm tham số chính:

| Nhóm cấu hình | Biến môi trường | Giá trị mặc định | Ý nghĩa |
| :--- | :--- | :--- | :--- |
| **Kết nối LLM** | `LLM_BASE_URL`, `LLM_MODEL`, `LLM_API_KEY` | `http://localhost:11434/v1` / `frob/qwen3.5-instruct:4b` | Địa chỉ và tên mô hình AI (dùng chung chuẩn OpenAI cho cả Ollama lẫn API đám mây) |
| **Ngữ cảnh & Suy luận** | `LLM_NUM_CTX`, `LLM_TEMPERATURE` | `4096` / `0.0` | Kích thước cửa sổ ngữ cảnh (đặt `0` khi dùng API đám mây) và độ ngẫu nhiên bằng 0 để ổn định kết quả |
| **Ngưỡng kiểm chứng** | `CITATION_THRESHOLD`, `NAME_MATCH_THRESHOLD` | `85` / `90` | Ngưỡng điểm tối thiểu (0–100) để chấp nhận câu trích dẫn khớp nguyên văn và khớp tên đối tác |
| **Cơ chế an toàn** | `ENABLE_VERIFIER`, `ENABLE_RETRY`, `MAX_RETRIES` | `true` / `true` / `2` | Bật/tắt bộ kiểm chứng chống ảo giác và số lượt hỏi lại tối đa nếu AI trích sai |
| **Định tuyến & Tách tác vụ** | `ENABLE_CONTEXT_ROUTER`, `ROUTER_MAX_TOKENS`, `ENABLE_MULTI_AGENT` | `true` / `1800` / `true` | Bật/tắt bộ lọc BM25 (giới hạn 1800 token/lượt) và chế độ chia 2 tác vụ nối tiếp |
| **Dữ liệu & Lưu trữ** | `DATABASE_URL`, `UPLOAD_DIR`, `MAX_UPLOAD_MB` | `.../contracts` / `./data/uploads` / `20` | Chuỗi kết nối PostgreSQL, thư mục lưu file tải lên và dung lượng tối đa cho phép (MB) |

<details>
<summary><b>Cấu trúc thư mục dự án</b></summary>

```text
codoveragsy-project/
├── app/
│   ├── agent/           # Điều phối luồng LangGraph (trạng thái, các bước xử lý, đồ thị)
│   ├── api/             # FastAPI endpoints và xử lý tác vụ nền
│   ├── core/            # Đọc cấu hình .env và thiết lập log chuẩn
│   ├── db/              # Bảng PostgreSQL (SQLAlchemy async) & dữ liệu đối tác mẫu
│   ├── extraction/      # Định nghĩa cấu trúc dữ liệu ra và bộ gọi LLM trích xuất
│   ├── guardrails/      # Chuẩn hóa tiếng Việt, kiểm chứng trích dẫn, phát hiện mâu thuẫn
│   ├── llm/             # Client chuẩn OpenAI và mẫu câu lệnh (prompts) cho từng tác vụ
│   ├── parsing/         # Đọc PDF/DOCX kèm cấu trúc bảng và lọc đầu/chân trang lặp
│   ├── reconciliation/  # Bộ đối soát thuần code với PostgreSQL
│   └── retrieval/       # Bộ lọc ngữ cảnh lai (BM25 + từ khóa + cửa sổ ngữ cảnh)
├── data/
│   ├── contracts/       # 12 hợp đồng mẫu DEV (PDF/DOCX) + đáp án chuẩn tại ground_truth/
│   ├── test/            # 18 hợp đồng kiểm thử độc lập (LaTeX, gồm kịch bản mâu thuẫn)
│   └── test_long/       # 8 hợp đồng dài 11 trang có bảng biểu & đầu/chân trang lặp
├── docs/                # Lộ trình kỹ thuật, sơ đồ đồ thị trạng thái và biểu đồ thực nghiệm
├── scripts/             # Sinh dữ liệu mẫu, chạy benchmark đánh giá, vẽ biểu đồ, kiểm tra nhanh
├── tests/               # 87 unit & integration tests (dùng LLM giả lập để chạy nhanh & ổn định)
├── ui/                  # Giao diện web Streamlit và bộ định dạng hiển thị highlight
├── docker-compose.yml   # Điều phối Postgres, Seed DB, API, UI (và profile Ollama tùy chọn)
└── .env.example         # Mẫu biến môi trường an toàn (không chứa khóa bí mật)
```

</details>

---

## 4. Kết quả thực nghiệm & Đánh giá hệ thống

Toàn bộ thí nghiệm được chạy thực tế trên phần cứng giới hạn (**GPU 4 GB VRAM, cửa sổ ngữ cảnh 4096 token**) với 4 tập dữ liệu khác nhau: tập **DEV** (12 hợp đồng 1–2 trang), tập **TEST** độc lập (18 hợp đồng có tình huống mâu thuẫn nội tại), tập **TEST_LONG** (8 hợp đồng dài 11 trang ~19.000 token kèm bảng biểu và tiêu đề lặp), và **10 hợp đồng thực tế dạng văn bản** thu thập ngoài đời (loại bỏ 1 file PDF dạng ảnh quét chưa hỗ trợ OCR).

### Tóm tắt hiệu quả kiến trúc đầy đủ so với phương án cơ bản

*Một tác vụ chạy thẳng toàn văn bản (`Single-Agent cơ bản`) bị sập hoàn toàn khi gặp hợp đồng dài, trong khi kiến trúc đầy đủ (`Lọc ngữ cảnh + Tách 2 tác vụ + Kiểm chứng`) đạt độ chính xác 100% trên mọi tập dữ liệu.*

| Tập dữ liệu | Single-Agent cơ bản (nhồi toàn văn bản) | Hệ thống đầy đủ (BM25 + 2 tác vụ nối tiếp + Kiểm chứng) | Thời gian xử lý trung vị |
| :--- | :---: | :---: | :---: |
| **DEV** (12 file ngắn) | 100% hoàn thành · 100% kết luận đúng | **100%** hoàn thành · **100%** kết luận đúng | `43.92s` / hợp đồng |
| **TEST** (18 file + mâu thuẫn) | 100% hoàn thành · 100% kết luận đúng | **100%** hoàn thành · **100%** kết luận đúng *(bắt 2/2 ca mâu thuẫn, 0% báo giả)* | `46.12s` / hợp đồng |
| **TEST_LONG** (8 file dài 11 trang) | **0.0%** *(8/8 lỗi tràn bộ nhớ 4096 token)* | **100%** hoàn thành · **100%** kết luận đúng *(giảm ~91% token, giữ 100% thông tin cần đọc)* | `63.81s` / hợp đồng |
| **Hợp đồng thật** (10 file hợp lệ) | **80.0%** *(2 file lớn bị tràn bộ nhớ 4096 token)* | **100%** *(xử lý mượt cả 2 file lớn & đọc thêm bảng Word tăng số trường xác minh)* | `41.65s` / hợp đồng |

![So sánh phương án cơ bản và hệ thống đầy đủ](docs/charts/03_v1_vs_v2_e2e_comparison.png)

![So sánh khả năng đọc bảng và xử lý file lớn trên hợp đồng thực tế](docs/charts/05_real_contracts_v1_vs_v2.png)

### So sánh mô hình AI nội bộ (4B, 9B) và mô hình đám mây (Gemini 3.5 Flash Lite)

*Bật bộ kiểm chứng bằng code giúp mô hình 4B nhỏ gọn chạy trên GPU 4 GB đạt độ tin cậy tương đương mô hình lớn hoặc mô hình đám mây mà không để lọt trường hợp báo "Sạch" giả.*

| Cấu hình mô hình (trên TEST + TEST_LONG) | Hoàn thành | Kết luận cuối đúng | Tỷ lệ báo `CLEAN` giả | Thời gian trung vị (P90) |
| :--- | :---: | :---: | :---: | :---: |
| **Qwen 3.5 Instruct 4B** — *Không bộ kiểm chứng* | 69.23% | 69.23% | 0.0% *(do lỗi tràn ngữ cảnh)* | `41.18s` (`53.08s`) |
| **Qwen 3.5 Instruct 4B** — *Hệ thống đầy đủ* | **100.0%** | **100.0%** | **0.0%** | `47.01s` (`65.46s`) |
| **Qwen 3.5 4B** — *Hệ thống đầy đủ* *(cứu từ bản trần 80.77%)* | **100.0%** | **100.0%** | **0.0%** | `54.04s` (`70.68s`) |
| **Qwen 3.5 9B** *(mẫu đối chứng 12 file)* — *Chạy trần* | 100.0% | 83.33% | **20.0%** | `138.68s` (`157.71s`) |
| **Gemini 3.5 Flash Lite** *(Cloud API)* — *Chạy trần* | 100.0% | 92.31% | **9.09%** *(2/22 ca)* | `6.87s` (`13.15s`) |
| **Gemini 3.5 Flash Lite** *(Cloud API)* — *Hệ thống đầy đủ* | **100.0%** | **100.0%** | **0.0%** | `10.66s` (`17.37s`) |

![Đường biên đánh đổi Độ chính xác và Độ trễ giữa các mô hình](docs/charts/04_pareto_frontier_models.png)

### Kiểm thử chịu tải (Stress Test) hàng rào chống ảo giác & Hiệu quả lọc ngữ cảnh

*Bài kiểm tra tiêm 1.827 lỗi giả lập chứng minh hàng rào code chặn sạch các ca cắt cụt bằng chứng và sai số liệu, đồng thời không bắt oan bất kỳ ca đúng nào (`0.0%` cảnh báo giả).*

- **Chặn cắt cụt câu trích dẫn:** Tăng tỷ lệ phát hiện từ `91.1%` lên `94.1%` (chặn tuyệt đối 100% ca cắt bỏ phần chứa giá trị).
- **Chặn sai 1 ký tự / con số (`wrong_value_1digit`):** Chặn 100% trường hợp sai số tiền, ngày tháng hoặc tỷ lệ phần trăm trong điều khoản thanh toán (tổng tỷ lệ phát hiện đạt `86.2%`; các ca lọt đều là đổi 1 chữ cái không mang nghĩa số học trong đoạn chữ tự do).
- **Chặn lỗi ngữ nghĩa & cấu trúc (bịa câu, gán nhầm số, thiếu trích dẫn):** Tăng từ `93.8%` lên `95.0%`.
- **Hiệu quả lọc ngữ cảnh BM25 trên hợp đồng 11 trang:** Cắt giảm khoảng `91%` lượng chữ đầu vào (từ ~`19.056` token xuống còn `1.665` token cho phần định danh và `1.751` token cho phần điều khoản) mà vẫn giữ nguyên **`100%` (55/55)** đoạn văn chứa đáp án đúng.

![Hiệu quả phát hiện ảo giác trên 1827 ca tiêm lỗi](docs/charts/01_stress_v1_vs_v2.png)

![Hiệu quả giảm lượng chữ đầu vào và giữ đủ ngữ cảnh của bộ lọc BM25](docs/charts/02_retrieval_reduction_recall.png)

<details>
<summary><b>Ghi chú tái lập kết quả thực nghiệm</b></summary>

- Bộ test tự động (`pytest -q`, 87 bài test) chạy hoàn toàn bằng dữ liệu và LLM giả lập nên cho kết quả tức thì (~11 giây) và ổn định trên mọi máy không cần GPU.
- Để tự chạy lại toàn bộ benchmark đo đạc với Ollama thật trên máy, sử dụng kịch bản trong [`scripts/run_eval_v2.py`](scripts/run_eval_v2.py) và [`scripts/plot_v2_comparison.py`](scripts/plot_v2_comparison.py) (thư mục lưu kết quả thô `data/eval/` đã được đưa vào `.gitignore` để giữ kho mã sạch gọn, còn 5 biểu đồ tổng hợp được lưu công khai tại `docs/charts/`).

</details>

---

## 5. Quyết định thiết kế & Giới hạn hiện tại

### Tại sao thiết kế theo hướng này?

- **Lọc ngữ cảnh bằng BM25 thay vì Vector Embedding:** Với hợp đồng tiếng Việt chứa nhiều mã số thuế, ngày tháng và tên riêng viết tắt, tìm kiếm từ khóa chính xác (BM25 + từ khóa pháp lý) bám sát chuỗi ký tự tốt hơn và hoàn toàn **không chiếm thêm VRAM** của GPU 4 GB.
- **Chạy tuần tự 2 tác vụ trích xuất thay vì song song:** Trên card đồ họa 4 GB VRAM, chạy đồng thời 2 yêu cầu tới Ollama sẽ gây nghẽn hàng đợi hoặc tràn bộ nhớ. Chạy nối tiếp giúp ổn định tuyệt đối và hỗ trợ hỏi lại đúng phần bị lỗi.
- **Tách rạch ròi vai trò AI và Code:** AI rất giỏi đọc hiểu ngôn ngữ tự nhiên lộn xộn trong hợp đồng, nhưng hay sai khi làm phép so sánh chặt chẽ. Để code thuần xử lý toàn bộ khâu chuẩn hóa số liệu, kiểm tra bằng chứng và đối soát giúp hệ thống dễ giải thích, dễ kiểm thử và sửa lỗi dự đoán được.

### Giới hạn hiện tại

- **Chưa hỗ trợ PDF dạng ảnh quét (Scan OCR):** Nếu tệp PDF chỉ là ảnh chụp không có lớp chữ (như `contract_001.pdf` trong tập thu thập thực tế), bộ đọc văn bản hiện tại chưa thể bóc tách chữ và cần tích hợp thêm bước OCR (như PaddleOCR hoặc Tesseract) ở giai đoạn sau.
- **Giới hạn ở cấu trúc một Bên A – một Bên B:** Sơ đồ dữ liệu hiện tại tối ưu cho hợp đồng song phương phổ biến; hợp đồng ba bên hoặc nhiều phụ lục tách rời giá trị theo từng đợt phức tạp cần mở rộng thêm trường trích xuất.
- **Nhạy cảm với lỗi đổi chữ cái đơn lẻ trong văn xuôi dài:** Ở điều khoản thanh toán viết hoàn toàn bằng chữ tự do (không có con số hay `%`), phép so khớp mờ ở ngưỡng 85 vẫn có thể bỏ qua lỗi sai 1 ký tự không làm thay đổi con số.

---

## Giấy phép

Dự án được phát hành theo giấy phép **MIT** — bạn có thể tự do tham khảo, chỉnh sửa và sử dụng cho mục đích học tập hoặc phát triển tiếp.
