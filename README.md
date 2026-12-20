# Hệ thống Multi-Agent Thẩm định & Đối soát Hợp đồng

> **Tự động đọc hợp đồng PDF/DOCX, trích xuất thông tin có cấu trúc kèm trích dẫn nguyên văn, kiểm chứng chống ảo giác LLM (hallucination) hoàn toàn bằng mã nguồn xác định, phát hiện mâu thuẫn nội tại và đối soát với PostgreSQL.**

[![Python 3.11+](https://img.shields.io/badge/Python-3.11%2B-3776AB?logo=python&logoColor=white)](https://www.python.org/)
[![FastAPI](https://img.shields.io/badge/FastAPI-Async-009688?logo=fastapi&logoColor=white)](https://fastapi.tiangolo.com/)
[![LangGraph](https://img.shields.io/badge/LangGraph-Multi--Agent-1C3C3C)](https://www.langchain.com/langgraph)
[![Vue 3](https://img.shields.io/badge/Vue_3-Tailwind_CSS-42B883?logo=vuedotjs&logoColor=white)](https://vuejs.org/)
[![PostgreSQL 16](https://img.shields.io/badge/PostgreSQL-16-4169E1?logo=postgresql&logoColor=white)](https://www.postgresql.org/)
[![Ollama](https://img.shields.io/badge/Ollama-4GB_VRAM_Ready-000000)](https://ollama.com/)
[![Tests](https://img.shields.io/badge/Tests-86_Backend_%2B_11_Vitest_UI-brightgreen)](#cách-3-chạy-phát-triển-cục-bộ--kiểm-thử)
[![License: MIT](https://img.shields.io/badge/License-MIT-green.svg)](#6-giấy-phép)

---

## 1. Bài toán & Nguyên tắc cốt lõi

Khi thẩm định hợp đồng từ đối tác (tệp PDF hoặc Word), nhân sự thường phải kiểm tra thủ công thông tin pháp nhân Bên B (tên công ty, mã số thuế, người đại diện), giá trị hợp đồng, thời hạn thanh toán rồi đối chiếu với danh sách đối tác phê duyệt. Nếu để mô hình ngôn ngữ lớn (LLM) đọc thẳng và tự kết luận, hệ thống dễ gặp **ảo giác** (bịa thông tin, chép lệch 1 chữ số, bỏ qua mâu thuẫn giữa các điều khoản) hoặc **tràn bộ nhớ ngữ cảnh (`4096` token)** khi chạy mô hình cục bộ 4B trên GPU 4 GB VRAM.

Hệ thống giải quyết bài toán trên bằng nguyên tắc **tách bạch tuyệt đối vai trò AI và mã nguồn xác định**:

- **AI chỉ trích xuất kèm bằng chứng:** LLM đọc đoạn ngữ cảnh đã lọc và trả về JSON có cấu trúc cho 7 trường thông tin, bắt buộc kèm **câu trích dẫn nguyên văn (`quote`)**.
- **100% kiểm chứng bằng code Python thuần:** Toàn bộ khâu chuẩn hóa dữ liệu Việt Nam, kiểm chứng câu trích dẫn, phát hiện mâu thuẫn nội tại và đối soát PostgreSQL đều chạy bằng thuật toán xác định — **tuyệt đối không dùng LLM chấm điểm lại LLM**.
- **Đầu ra minh bạch:** Kết luận tổng thể (`CLEAN`, `NEEDS_REVIEW`, `DISCREPANCY_FOUND`), bản chiếu toàn văn PDF/DOCX tô sáng **2 màu** (**vàng** cho trích dẫn nguồn, **xanh ngọc** cho giá trị trích xuất), danh sách cảnh báo chi tiết và nhật ký thực thi từng bước.

<details open>
<summary><b>7 trường thông tin trích xuất & 5 loại cảnh báo nghiệp vụ</b></summary>

| Trường thông tin          | Vai trò nghiệp vụ                                      |  Bắt buộc?   | Quy tắc kiểm chứng bằng code                                               |
| :------------------------ | :----------------------------------------------------- | :----------: | :------------------------------------------------------------------------- |
| **Tên Bên A**             | Đơn vị/cá nhân chủ quản (Bên giao/Bên cho thuê)        |   Tùy chọn   | Chuẩn hóa tên doanh nghiệp (`TNHH`, `CP`...) và khớp trong câu trích       |
| **Tên Bên B**             | Đối tác cần thẩm định                                  | **Bắt buộc** | Chuẩn hóa tên doanh nghiệp & so khớp mờ (`>= 90`) với PostgreSQL           |
| **Mã số thuế Bên B**      | Mã số thuế 10 số (hoặc CCCD/CMND cá nhân)              | **Bắt buộc** | Tách chữ số gốc (bỏ hậu tố chi nhánh) và kiểm tra xuất hiện đúng           |
| **Người đại diện Bên B**  | Người đại diện theo pháp luật của đối tác              |   Tùy chọn   | Chuẩn hóa họ tên và đối chiếu với hồ sơ đối tác                            |
| **Giá trị hợp đồng**      | Tổng giá trị giao dịch / giá thuê / phí bảo hiểm (VNĐ) | **Bắt buộc** | Quy đổi chữ/số (`tỷ`, `triệu`, `VNĐ`) về số nguyên và so hạn mức           |
| **Ngày hiệu lực**         | Ngày ký hoặc ngày bắt đầu có hiệu lực                  |   Tùy chọn   | Chuẩn hóa các định dạng ngày Việt Nam về chuẩn ISO                         |
| **Điều khoản thanh toán** | Tiến độ, tỷ lệ `%`, số ngày hoặc định kỳ đóng phí      |   Tùy chọn   | So khớp mờ (`>= 85`) **và** bắt buộc khớp chính xác mọi tỷ lệ `%`, số ngày |

| Loại cảnh báo        | Ý nghĩa                                                                     |  Kết luận tổng thể  |
| :------------------- | :-------------------------------------------------------------------------- | :-----------------: |
| `ENTITY_NOT_FOUND`   | Không tìm thấy đối tác Bên B theo cả MST lẫn tên trong DB                   | `DISCREPANCY_FOUND` |
| `IDENTITY_MISMATCH`  | Sai MST, sai tên công ty hoặc sai người đại diện so với DB                  | `DISCREPANCY_FOUND` |
| `VALUE_OVER_LIMIT`   | Giá trị hợp đồng vượt hạn mức tối đa cho phép của đối tác                   | `DISCREPANCY_FOUND` |
| `INTERNAL_CONFLICT`  | Hai điều khoản trong cùng hợp đồng ghi lệch giá trị (`> 1%`), MST hoặc ngày |   `NEEDS_REVIEW`    |
| `NEEDS_HUMAN_REVIEW` | Thiếu trường bắt buộc hoặc trích dẫn vẫn lỗi sau tối đa `MAX_RETRIES` lượt  |   `NEEDS_REVIEW`    |

</details>

---

## 2. Kiến trúc & Quy trình xử lý 6 bước

Để vận hành ổn định trên phần cứng phổ thông (**GPU 4 GB VRAM, `num_ctx=4096`**) kể cả với hợp đồng dài 10–40 trang, hệ thống tổ chức luồng xử lý trên **LangGraph** theo kiến trúc **Đa tác tử tuần tự (Sequential Multi-Agent)** kết hợp lọc ngữ cảnh **BM25**:

```mermaid
flowchart LR
    A["1. Đọc tài liệu<br/>(PDF/DOCX + Bảng)"] --> B["2. Lọc ngữ cảnh<br/>(BM25 + Từ khóa)"]
    B --> C["3. Trích xuất tuần tự<br/>(Định danh -> Điều khoản)"]
    C --> D{"4. Kiểm chứng code thuần<br/>(Trích dẫn + Mâu thuẫn)"}
    D -- "Lỗi bằng chứng" --> E["5. Thử lại đúng tác tử<br/>(Tối đa MAX_RETRIES)"]
    E --> D
    D -- "Đạt / Hết lượt" --> F["6. Đối soát PostgreSQL<br/>& Bản chiếu Highlight"]
```

1. **Đọc tài liệu nhận diện bố cục ([`app/parsing/document_parser.py`](app/parsing/document_parser.py)):** Đọc cả đoạn văn xuôi lẫn bảng biểu trong DOCX/PDF theo đúng thứ tự xuất hiện, tự động khử tiêu đề/chân trang lặp trên tài liệu nhiều trang và từ chối sớm PDF ảnh quét không có lớp chữ.
2. **Định tuyến ngữ cảnh BM25 kết hợp ([`app/retrieval/context_router.py`](app/retrieval/context_router.py)):** Chạy hoàn toàn trên CPU (0 MB VRAM), phân biệt dòng khai báo định danh với câu điều khoản dài, tự neo khối Bên A/Bên B dù nằm sau nhiều trang bìa/mục lục, áp hạn mức từng nhóm tín hiệu con (tiền tệ, ngày hiệu lực, thanh toán/đóng phí) và giới hạn mỗi lượt gọi dưới `1.800` token.
3. **Trích xuất Đa tác tử tuần tự ([`app/extraction/extractor.py`](app/extraction/extractor.py)):** Chạy nối tiếp Tác tử 1 (4 trường định danh) → Tác tử 2 (3 trường tài chính/thời hạn) trên cùng một kết nối chuẩn OpenAI (hỗ trợ Ollama cục bộ lẫn Gemini API), hợp nhất kết quả có kiểm soát quyền sở hữu từng trường.
4. **Kiểm chứng trích dẫn & Bắt mâu thuẫn nội tại ([`app/guardrails/`](app/guardrails/)):** Xác minh câu trích dẫn trên toàn văn chuẩn hóa (ngưỡng `85`), chặn lỗ hổng cắt cụt câu trích dẫn, siết khớp chính xác số/tỷ lệ `%` của điều khoản thanh toán, tính tọa độ trang + token `[start, end)` để tô sáng hai màu, và quét mâu thuẫn nội tại giữa các điều khoản.
5. **Thử lại có mục tiêu ([`app/agent/graph.py`](app/agent/graph.py)):** Chỉ gọi lại đúng tác tử phụ trách trường bị lỗi kèm lý do sai cụ thể (tối đa `MAX_RETRIES=2` lượt).
6. **Đối soát PostgreSQL & Trực quan hóa ([`app/reconciliation/engine.py`](app/reconciliation/engine.py), [`frontend/`](frontend/)):** Chỉ dùng các trường đạt `VERIFIED` để đối soát với bảng `master_entities`, lưu kết quả + `trace_log` xuống PostgreSQL và hiển thị theo thời gian thực trên giao diện **Vue 3**.

### Bản đồ thành phần mã nguồn

| Thành phần                   | Chức năng chính                                                                                                   | Đường dẫn                                                                                                                                |
| :--------------------------- | :---------------------------------------------------------------------------------------------------------------- | :--------------------------------------------------------------------------------------------------------------------------------------- |
| **Giao diện Web (Vue 3)**    | Upload kéo-thả, tiến trình thực thi trực tiếp, bản chiếu PDF/DOCX tô sáng 2 màu, lịch sử phiên                    | [`frontend/`](frontend/)                                                                                                                 |
| **Backend REST API**         | FastAPI bất đồng bộ, chạy nền LangGraph, stream `trace_log`, xuất preview tô sáng                                 | [`app/api/routes.py`](app/api/routes.py), [`app/main.py`](app/main.py)                                                                   |
| **Điều phối LangGraph**      | Đồ thị trạng thái Đa tác tử tuần tự, phân quyền ghép trường, vòng lặp thử lại                                     | [`app/agent/graph.py`](app/agent/graph.py), [`app/agent/nodes.py`](app/agent/nodes.py)                                                   |
| **Đọc tài liệu & Preview**   | Phân tách PDF/DOCX kèm bảng biểu; render trang PDF & HTML tô sáng vàng/xanh                                       | [`app/parsing/document_parser.py`](app/parsing/document_parser.py), [`app/parsing/document_preview.py`](app/parsing/document_preview.py) |
| **Bộ định tuyến BM25**       | Lọc ngữ cảnh đa miền (thương mại, vận chuyển, bảo hiểm, thuê đất, gia công)                                       | [`app/retrieval/context_router.py`](app/retrieval/context_router.py)                                                                     |
| **Hàng rào kiểm chứng**      | Chuẩn hóa tiền/ngày/MST/tên công ty, kiểm chứng trích dẫn, phát hiện mâu thuẫn                                    | [`app/guardrails/`](app/guardrails/)                                                                                                     |
| **Đối soát & Cơ sở dữ liệu** | Luật đối soát thuần code và 4 bảng PostgreSQL (`master_entities`, `contracts`, `contract_entities`, `audit_logs`) | [`app/reconciliation/engine.py`](app/reconciliation/engine.py), [`app/db/`](app/db/)                                                     |

---

## 3. Hướng dẫn cài đặt & Chạy thực tế

### Yêu cầu hệ thống

- **Docker Desktop** (khuyên dùng để khởi chạy trọn bộ PostgreSQL + Backend + Giao diện Vue 3).
- **LLM Backend:**
    - _Chạy cục bộ miễn phí (mặc định):_ Cài [Ollama](https://ollama.com/) trên máy và tải mô hình `ollama pull frob/qwen3.5-instruct:4b` (khuyến nghị GPU >= 4 GB VRAM).
    - _Chạy qua API đám mây (tùy chọn):_ Đổi `LLM_BASE_URL`, `LLM_MODEL`, `LLM_API_KEY` trong `.env` sang bất kỳ dịch vụ tương thích OpenAI nào (như Gemini API).

### Cách 1: Khởi chạy trọn bộ bằng Docker Compose (Khuyên dùng)

```bash
# 1. Tải mã nguồn và tạo tệp cấu hình môi trường
git clone https://github.com/anh1650000/codoveragsy-project.git
cd codoveragsy-project
cp .env.example .env    # Windows PowerShell: Copy-Item .env.example .env

# 2. Tải mô hình cục bộ trên Ollama (nếu dùng Ollama trên máy chủ)
ollama pull frob/qwen3.5-instruct:4b

# 3. Dựng và chạy toàn bộ hệ thống (postgres + db-init + api + giao diện Vue 3)
docker compose up -d --build
```

> _Tùy chọn:_ Muốn chạy luôn Ollama trong Docker container thì đổi `DOCKER_LLM_BASE_URL=http://ollama:11434/v1` trong `.env` và chạy `docker compose --profile ollama up -d --build`.

**Truy cập ngay sau khi khởi chạy:**

- **Giao diện người dùng (Vue 3):** `http://localhost:8501`
- **Tài liệu API tương tác (Swagger UI):** `http://localhost:8000/docs`
- **Kiểm tra trạng thái API:** `http://localhost:8000/api/v1/healthz`

### Cách 2: Gọi trực tiếp qua REST API

| Phương thức | Đường dẫn                                 | Chức năng                                                                         | Mã phản hồi chính          |
| :---------- | :---------------------------------------- | :-------------------------------------------------------------------------------- | :------------------------- |
| `POST`      | `/api/v1/contracts/upload`                | Tải tệp `.pdf` / `.docx` (multipart), kiểm tra định dạng & dung lượng             | `201`, `415`, `413`        |
| `POST`      | `/api/v1/audit/process/{contract_id}`     | Kích hoạt dây chuyền thẩm định chạy nền                                           | `202`, `404`, `409`, `503` |
| `GET`       | `/api/v1/audit/result/{contract_id}`      | Tra cứu trạng thái, 7 trường, cảnh báo (`?include_trace=true` để lấy `trace_log`) | `200`, `404`               |
| `GET`       | `/api/v1/contracts/{contract_id}/preview` | Kết xuất toàn bộ trang PDF/DOCX tô sáng 2 màu (`?field_name=...` để lọc trường)   | `200`, `404`               |
| `GET`       | `/api/v1/healthz`                         | Kiểm tra sức khỏe dịch vụ API                                                     | `200`                      |

### Cách 3: Chạy phát triển cục bộ & Kiểm thử

```bash
# --- Backend Python ---
python -m venv .venv
# Windows: .venv\Scripts\activate  |  Linux/macOS: source .venv/bin/activate
pip install -r requirements.txt

# Chạy toàn bộ 86 bài test tự động (không cần GPU/Ollama)
pytest -q

# Chạy thử 1 hợp đồng qua CLI
python scripts/run_graph.py data/contracts/hd_001.pdf

# --- Frontend Vue 3 (tùy chọn phát triển nóng ở cổng 5173) ---
cd frontend
npm install
npm test        # Chạy bộ unit test Vitest cho frontend
npm run dev     # Mở chế độ dev tại http://localhost:5173
```

### Các biến môi trường chính (`.env`)

Sao chép từ [`.env.example`](.env.example):

| Nhóm           | Biến môi trường                                                    | Mặc định                                                 | Ý nghĩa                                                                |
| :------------- | :----------------------------------------------------------------- | :------------------------------------------------------- | :--------------------------------------------------------------------- |
| **LLM**        | `LLM_BASE_URL`, `LLM_MODEL`, `LLM_API_KEY`                         | `http://localhost:11434/v1` / `frob/qwen3.5-instruct:4b` | Điểm kết nối chuẩn OpenAI (Ollama cục bộ hoặc API đám mây)             |
| **Ngữ cảnh**   | `LLM_NUM_CTX`, `LLM_TEMPERATURE`                                   | `4096` / `0`                                             | Giới hạn ngữ cảnh cho GPU 4 GB VRAM và nhiệt độ `0` để ổn định kết quả |
| **Ngưỡng**     | `CITATION_THRESHOLD`, `NAME_MATCH_THRESHOLD`                       | `85` / `90`                                              | Ngưỡng khớp câu trích dẫn nguồn và ngưỡng so khớp tên đối tác          |
| **Kiểm soát**  | `ENABLE_VERIFIER`, `ENABLE_RETRY`, `MAX_RETRIES`                   | `true` / `true` / `2`                                    | Bật/tắt hàng rào chống ảo giác và số lượt thử lại mục tiêu tối đa      |
| **Định tuyến** | `ENABLE_CONTEXT_ROUTER`, `ROUTER_MAX_TOKENS`, `ENABLE_MULTI_AGENT` | `true` / `1800` / `true`                                 | Lọc BM25 (trần `1800` token/tác tử) và chế độ Đa tác tử tuần tự        |
| **Dữ liệu**    | `DATABASE_URL`, `UPLOAD_DIR`, `MAX_UPLOAD_MB`                      | `.../contracts` / `./data/uploads` / `10`                | Kết nối PostgreSQL, thư mục tải lên và giới hạn dung lượng tệp (MB)    |

---

## 4. Kết quả thực nghiệm & Đánh giá hệ thống

Toàn bộ thực nghiệm đo đạc trên máy trạm cấu hình **Intel Core i5-11400H, 24 GB RAM, NVIDIA RTX 3050 4 GB VRAM (`num_ctx=4096`)** với 4 tập kiểm chuẩn: **DEV** (12 tệp), **TEST** LaTeX độc lập (18 tệp, có ca mâu thuẫn), **TEST_LONG** (8 tệp dài 10–15 trang kèm bảng biểu & tiêu đề lặp) và **REAL** (10 hợp đồng thực tế có lớp chữ; loại 1 PDF ảnh quét bị từ chối an toàn).

### So sánh Đơn tác tử cơ bản (V1) với Hệ thống Đa tác tử đầy đủ (V2)

| Tập dữ liệu                    |    Đơn tác tử cơ bản (nhồi toàn văn)    |     Hệ thống đầy đủ (BM25 + Đa tác tử tuần tự + Kiểm chứng)      | Thời gian trung vị (V2) |
| :----------------------------- | :-------------------------------------: | :--------------------------------------------------------------: | :---------------------: |
| **DEV** (12 tệp ngắn)          |       100% hoàn thành · 100% đúng       |               **100%** hoàn thành · **100%** đúng                |     `43.92s` / tệp      |
| **TEST** (18 tệp + mâu thuẫn)  |       100% hoàn thành · 100% đúng       | **100%** hoàn thành · **100%** đúng _(bắt 2/2 mâu thuẫn, 0% FP)_ |     `46.12s` / tệp      |
| **TEST_LONG** (8 tệp 11 trang) |    **0.0%** _(8/8 tràn 4096 token)_     |  **100%** hoàn thành · **100%** đúng _(nén ~91%, Recall 100%)_   |     `63.81s` / tệp      |
| **Hợp đồng thật** (10 tệp)     | **80.0%** _(2 tệp dài tràn 4096 token)_ |     **100%** _(giải cứu cả 2 tệp dài & đọc thêm bảng Word)_      |     `41.65s` / tệp      |

![So sánh Đơn tác tử và Đa tác tử tuần tự](docs/charts/03_v1_vs_v2_e2e_comparison.png)

![So sánh xử lý 10 hợp đồng thực tế](docs/charts/05_real_contracts_v1_vs_v2.png)

### Biên giới Pareto: Mô hình cục bộ 4B, 9B chạy trần và Gemini 3.5 Flash Lite

_Đặt mô hình 4B cục bộ vào kiến trúc Đa tác tử + Kiểm chứng mã thuần đạt độ tin cậy vượt xa mô hình 9B chạy trần và triệt tiêu hoàn toàn lỗi báo `CLEAN` giả của cả mô hình đám mây._

| Cấu hình mô hình (trên TEST + TEST_LONG, `n=26`; riêng 9B `n=12`)   | Hoàn thành | Kết luận đúng |       Tỷ lệ `CLEAN` giả       |    Trung vị (P90)     |
| :------------------------------------------------------------------ | :--------: | :-----------: | :---------------------------: | :-------------------: |
| **Qwen 3.5 Instruct 4B** — _V1 trần_                                |   69.23%   |    69.23%     | 0.0% _(do lỗi tràn ngữ cảnh)_ |  `41.18s` (`53.08s`)  |
| **Qwen 3.5 Instruct 4B** — _Hệ thống đầy đủ (V2)_                   | **100.0%** |  **100.0%**   |           **0.0%**            |  `47.01s` (`65.46s`)  |
| **Qwen 3.5 4B** — _Hệ thống đầy đủ (V2)_ _(cứu từ bản trần 80.77%)_ | **100.0%** |  **100.0%**   |           **0.0%**            |  `54.04s` (`70.68s`)  |
| **Qwen 3.5 9B** — _Chạy trần_                                       |   100.0%   |    83.33%     |     **20.0%** _(2/10 ca)_     | `138.68s` (`157.71s`) |
| **Gemini 3.5 Flash Lite** _(Cloud)_ — _Chạy trần_                   |   100.0%   |    92.31%     |     **9.09%** _(2/22 ca)_     |  `6.87s` (`13.15s`)   |
| **Gemini 3.5 Flash Lite** _(Cloud)_ — _Hệ thống đầy đủ (V2)_        | **100.0%** |  **100.0%**   |           **0.0%**            |  `10.66s` (`17.37s`)  |

![Biên giới Pareto giữa các mô hình](docs/charts/04_pareto_frontier_models.png)

### Kiểm thử chịu tải (1.827 ca) & Hiệu quả Bộ định tuyến BM25

- **Stress Test 1.827 ca ở ngưỡng `85`:** Tổng tỷ lệ phát hiện hư hỏng tăng từ **`51.5%` → `82.6%`**, chặn cắt cụt trích dẫn **`91.1%` → `94.1%`**, lỗi ngữ nghĩa **`93.8%` → `95.0%`**, bịa trích dẫn **`99.5%`**, giữ **`0.0%` báo động giả** trên 203 ca sạch.
- **Định tuyến BM25 trên hợp đồng 11 trang (`TEST_LONG`):** Cắt giảm **`91.27%`** (nhóm Định danh) và **`90.81%`** (nhóm Điều khoản) dung lượng đầu vào nhưng vẫn giữ **`100.0%` (55/55)** độ phủ truy xuất `Recall@K`.
- **Gia cố đa miền (V2.1 — [`docs/IMPROVEMENT_LOG_ROUTER_V2_1.md`](docs/IMPROVEMENT_LOG_ROUTER_V2_1.md)):** Mở rộng hỗ trợ hợp đồng có nhiều trang bìa/mục lục và hợp đồng bảo hiểm/vận chuyển/thuê đất dài tới `31.302` token, khôi phục độ phủ truy xuất từ `0%` lên `100%` trong giới hạn `1.800` token/tác tử.

![Hiệu quả phát hiện ảo giác trên 1827 ca](docs/charts/01_stress_v1_vs_v2.png)

![Hiệu quả nén ngữ cảnh và giữ Recall của BM25](docs/charts/02_retrieval_reduction_recall.png)

---

## 5. Giới hạn hiện tại & Hướng phát triển

- **Chưa hỗ trợ PDF ảnh chụp quét (Scanned PDF):** Hệ thống chủ động từ chối sớm PDF không có lớp văn bản để tránh ảo giác; hướng mở rộng tiếp theo là tích hợp nhánh OCR tiếng Việt (PaddleOCR / Tesseract) chỉ chạy khi phát hiện tệp ảnh.
- **Biến thể đổi 1 chữ cái phi số trên điều khoản thanh toán dài:** 28/203 ca thay 1 chữ cái thường (không lệch số `%` hay ngày) trong chuỗi thanh toán dài vẫn vượt ngưỡng `85`; có thể siết thêm bằng đối chiếu từ khóa phương thức thanh toán.
- **Hợp đồng dân sự cá nhân & Duyệt thủ công (Human-in-the-loop):** Có thể mở rộng bảng tra cứu theo số CCCD/CMND và bổ sung nút phê duyệt/lưu đối tác mới trực tiếp từ giao diện web.

---

## 6. Giấy phép

Dự án được phát hành theo giấy phép [MIT License](LICENSE). Toàn bộ dữ liệu công ty và hợp đồng mẫu trong kho lưu trữ đều là dữ liệu giả lập phục vụ nghiên cứu và học thuật.
