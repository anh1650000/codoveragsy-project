# Sơ đồ StateGraph — Contract & Document Verification Agent

Sơ đồ dưới đây phản ánh đúng cấu trúc `StateGraph` đã biên dịch trong [`app/agent/graph.py`](../app/agent/graph.py) cho cả hai chế độ chạy V2 Multi-Agent (`ENABLE_MULTI_AGENT=true`) và V1 Single-Agent đối chứng (`ENABLE_MULTI_AGENT=false`).

## 1. Kiến trúc V2 — Multi-Agent Tuần Tự (`ENABLE_MULTI_AGENT=true`)

Phân biệt rõ **Node xử lý bằng code thuần** (hình chữ nhật) và **Agent LLM dùng chung Qwen qua Ollama** (hình bo tròn / viền nổi):

```mermaid
flowchart TD
    START([START]) --> parse_node["parse_node [Code thuần]<br/>(Layout-aware PDF/DOCX + lọc header/footer + bảng)"]
    parse_node --> route_context_node["route_context_node [Code thuần]<br/>(Hybrid BM25 + keyword boost + ±1 neighbor, budget 1800 tokens)"]
    route_context_node --> party_extraction_node(["party_extraction_node [LLM Agent]<br/>(4 trường định danh Bên A/Bên B/MST/đại diện)"])
    party_extraction_node --> contract_terms_extraction_node(["contract_terms_extraction_node [LLM Agent]<br/>(3 trường giá trị, ngày hiệu lực, thanh toán)"])
    contract_terms_extraction_node --> merge_extractions_node["merge_extractions_node [Code thuần]<br/>(Ghép RawExtraction + kiểm tra ownership)"]
    merge_extractions_node --> verify_citation_node["verify_citation_node [Code thuần]<br/>(Verifier V2: quote gốc + norm_quote + khóa số payment + token offset)"]

    verify_citation_node -->|"retry: còn field lỗi<br/>& ENABLE_RETRY=true<br/>& retry_count < MAX_RETRIES"| targeted_retry_node(["targeted_retry_node [LLM Agent có chọn lọc]<br/>(Chỉ gọi lại đúng agent sở hữu field lỗi)"])
    targeted_retry_node --> verify_citation_node

    verify_citation_node -->|"reconcile: không còn lỗi,<br/>ENABLE_VERIFIER=false,<br/>ENABLE_RETRY=false,<br/>hoặc retry_count >= MAX_RETRIES"| detect_conflicts_node["detect_conflicts_node [Code thuần]<br/>(CrossClauseConflictDetector: mâu thuẫn tiền/MST/ngày)"]

    detect_conflicts_node --> reconcile_db_node["reconcile_db_node [Code thuần]<br/>(Gom NEEDS_HUMAN_REVIEW + INTERNAL_CONFLICT & đối soát PostgreSQL)"]
    reconcile_db_node --> generate_report_node["generate_report_node [Code thuần]<br/>(Tổng hợp report, overall_result & routing_metrics)"]
    generate_report_node --> END([END])
```

## 2. Kiến trúc V1 — Single-Agent Đối Chứng (`ENABLE_MULTI_AGENT=false`)

```mermaid
flowchart TD
    START([START]) --> parse_node["parse_node [Code thuần]<br/>(Đọc PDF/DOCX thành chunks)"]
    parse_node --> extract_node(["extract_node [LLM Agent]<br/>(Trích xuất gộp 7 trường + quote)"])
    extract_node --> verify_citation_node["verify_citation_node [Code thuần]<br/>(Kiểm chứng quote & value-in-quote)"]

    verify_citation_node -->|"retry: còn field lỗi<br/>& ENABLE_RETRY=true<br/>& retry_count < MAX_RETRIES"| retry_extraction_node(["retry_extraction_node [LLM Agent]<br/>(Chỉ hỏi lại field lỗi, tăng retry_count)"])
    retry_extraction_node --> verify_citation_node

    verify_citation_node -->|"reconcile: hết lỗi hoặc hết lượt"| reconcile_db_node["reconcile_db_node [Code thuần]<br/>(Gom NEEDS_HUMAN_REVIEW & đối soát PostgreSQL)"]

    reconcile_db_node --> generate_report_node["generate_report_node [Code thuần]<br/>(Tổng hợp report & overall_result)"]
    generate_report_node --> END([END])
```

## Ghi chú cho Báo cáo Chương 3

- **State dùng chung (`ContractAuditState`):** lưu `chunks`, `party_chunks`, `terms_chunks`, `routing_metrics`, `party_extraction`, `terms_extraction`, `raw_extraction`, `verified_fields` (gồm `token_start`, `token_end`, `evidence_context`), `retry_count`, `conflict_items`, `audit_items`, `overall_result`, `report` và `trace_log` (dùng reducer `operator.add` để nối dồn lịch sử từng bước qua các vòng lặp retry).
- **Thực thi tuần tự cho 4 GB VRAM:** `party_extraction_node` chạy xong mới tới `contract_terms_extraction_node`, không gọi LLM song song; dùng chung một module client `app/llm/client.py` và cấu hình `.env`.
- **Bảo toàn quyền sở hữu field (Field Ownership) & Targeted Retry:** `merge_extractions_node` ghép tách biệt 4 trường định danh và 3 trường điều khoản bằng code thuần. Khi `targeted_retry_node` chạy, các trường lỗi được phân nhóm theo `PARTY_FIELDS` / `TERMS_FIELDS` để chỉ gọi lại đúng agent sở hữu và chỉ cập nhật đúng các trường lỗi, tuyệt đối không ghi đè các trường đã `VERIFIED`.
- **Chặn lặp vô hạn:** hàm định tuyến `route_after_verify` chỉ quay lại retry khi đồng thời thỏa mãn `ENABLE_VERIFIER=true`, `ENABLE_RETRY=true`, `retry_count < MAX_RETRIES` và còn trường mang trạng thái `QUOTE_NOT_FOUND` hoặc `VALUE_NOT_IN_QUOTE`.
- **Phát hiện mâu thuẫn nội tại (`CrossClauseConflictDetector`):** chạy ngay trước `reconcile_db_node` (hoặc bên trong `reconcile_db_node` khi ở chế độ single-agent có bật `ENABLE_CONFLICT_DETECTOR=true`) để sinh `INTERNAL_CONFLICT` → `NEEDS_REVIEW`, ngăn tình trạng trả `CLEAN` giả.
