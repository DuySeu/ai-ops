# analyzers/ai (giai đoạn 2, chưa có code)

Thư mục này giữ chỗ cho lớp AI. Chưa có module Python nào, và `analyzers/` không phải package.

## Mục tiêu

- **Tóm tắt nguyên nhân.** Với issue mới hoặc tái phát, đọc stacktrace, message, context và vài event gần nhất, viết 2–3 câu: lỗi gì, có thể do đâu, nên xem chỗ nào. Đoạn này được thêm vào email.
- **Gom lỗi cùng gốc.** Nhiều issue khác fingerprint nhưng cùng nguyên nhân (ví dụ provider LLM trả 429 làm hỏng ba đường code khác nhau) thì gộp vào một email.
- **Phát hiện bất thường** (`analyzers/anomaly`, cũng chưa có): số lỗi hoặc số WARNING của một service tăng đột biến so với bình thường.

## Chỗ cắm vào pipeline

Spec đặt bước `analyze` giữa "group" và "alert policy". Khi làm:

1. Thêm protocol `Analyzer` vào `src/aiops/core/ports.py`, ví dụ `async def analyze(issue, recent_events) -> Analysis`.
2. Gọi analyzer ngoài transaction ingest, để một lần gọi LLM chậm không giữ khoá DB. Cách đơn giản: dispatcher gọi analyzer cho alert `new`/`reopened` ngay trước khi render, kết quả để trong `payload` (rồi vẫn qua `redact_payload()`).
3. Analyzer lỗi hoặc quá thời gian thì vẫn gửi email như hiện tại, không có phần tóm tắt. Không được để lớp AI làm mất cảnh báo.
4. Đặt trần chi phí theo ngày cho mỗi dự án, giống trần email.

## Chưa chốt

- Provider và model: dùng lại cách trip-planner gọi LLM (OpenRouter, OpenAI hoặc Bedrock).
- Dữ liệu gửi cho LLM phải được redact trước, như email.
