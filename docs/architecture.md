# Kiến trúc

Một codebase Python (`src/aiops`), một image, hai process: `api` (FastAPI) và `worker` (các vòng lặp asyncio). Lõi `core/` là code thuần. Nguồn log và kênh cảnh báo là adapter, nối với lõi qua các protocol trong `src/aiops/core/ports.py`. Spec gốc: [2026-11-30-ai-ops-design.md](2026-11-30-ai-ops-design.md).

## Các lớp

| Lớp | Đường dẫn | Việc | Được import |
|---|---|---|---|
| Lõi | `src/aiops/core/` | Model (`LogEvent`, `Alert`...), fingerprint, đọc traceback, rule, policy, redact, protocol | Chỉ thư viện chuẩn và pydantic |
| Cấu hình | `src/aiops/settings.py`, `src/aiops/config/projects.py` | Biến môi trường, nạp và validate `projects/*.yaml`, route app → dự án | `core` |
| Lưu trữ | `src/aiops/storage/` | Pool, migration, repository chạy SQL trong `sql/queries/` | `core`, `config` |
| Ứng dụng | `src/aiops/processing.py`, `src/aiops/dispatch.py`, `src/aiops/maintenance.py` | Ingest, gửi outbox, tổng hợp/resolve/retention. Ghép lõi với DB | `core`, `config`, `storage` |
| Nguồn | `src/aiops/sources/` | Adapter `fly` (pull + push), `health` (probe) | các lớp trên, httpx |
| Kênh | `src/aiops/notifiers/` | Adapter `gmail` | `core`, aiosmtplib, Jinja2 |
| Process | `src/aiops/api/`, `src/aiops/workers/` | Dựng mọi thứ từ registry rồi chạy | tất cả |

### Quy tắc của `core/`

`core/` không import `aiops.sources`, `aiops.notifiers`, `aiops.storage`, `aiops.api`, `aiops.workers`, cũng không import httpx, psycopg, aiosmtplib. Lõi không đọc giờ hệ thống: hàm nào cần thời gian thì nhận tham số `now: datetime`. `tests/unit/core/test_core_imports.py` kiểm tra quy tắc import, nên vi phạm sẽ làm test đỏ.

Nhờ vậy, thêm nguồn hay kênh mới không phải sửa lõi. Chỗ phải sửa là registry và model cấu hình (xem [adding-a-source.md](adding-a-source.md), [adding-a-notifier.md](adding-a-notifier.md)).

## Ports

Ba protocol trong `src/aiops/core/ports.py`:

- `PullSource`: `name`, `interval_s`, `async poll() -> Sequence[LogEvent]`, `async commit()`. Worker gọi `poll()` theo chu kỳ, đưa kết quả vào `ingest_events`, ghi xong mới gọi `commit()` để lưu cursor. Ví dụ: `FlyPuller`.
- `PushParser`: `name`, `parse(payload) -> Sequence[LogEvent]`, raise `ValueError` khi payload sai. `POST /ingest/{name}` dùng nó. Ví dụ: `FlyPushParser`.
- `Notifier`: `channel`, `async send(alert, recipients)`, raise `NotifyError` khi gửi lỗi. Ví dụ: `GmailNotifier`.

Health probe (`src/aiops/sources/health/probe.py`) không theo protocol nào. Nó ghi thẳng `DOWN`/`RECOVERED` vào outbox, vì nó không sinh log event.

## Luồng của một dòng log

1. **Thu.** `FlyPuller.poll()` đọc trang log từ cursor, tra process group qua Machines API, gọi `parse_fly_line()` ra `LogEvent` đã có `project_id`. Đường push: `POST /ingest/fly` → `FlyPushParser` → `route_app()` tìm dự án sở hữu app.
2. **Ingest** (`src/aiops/processing.py`, một savepoint mỗi event):
   - `should_store`: từ `WARNING` trở lên và không khớp `ignore` của dự án. Còn lại bị bỏ.
   - `should_alert`: từ `ERROR` trở lên thì tính fingerprint, tìm issue, `decide()` ra mới / tái phát / lặp.
   - Ghi event. Trùng `(project_id, source, source_id)` thì rollback savepoint: không đếm thêm, không alert.
   - Issue mới hoặc tái phát: ghi một dòng `alerts_outbox` cho mỗi kênh của dự án. Lặp lại thì tăng `pending_count` cho email tổng hợp.
3. **Gửi** (`src/aiops/dispatch.py`, 5 giây một lần): claim từng dòng bằng `FOR UPDATE SKIP LOCKED`, xét trần, `redact_payload()`, gọi notifier, ghi `sent` / thử lại / `failed` / `dropped`.

## Worker

`python -m aiops.workers.main` chạy một `asyncio.TaskGroup`, mỗi việc một vòng `run_every`:

| Vòng | Chu kỳ |
|---|---|
| Puller mỗi `(dự án, môi trường, app)` | `poll_interval_s` trong yaml, mặc định 5 giây |
| Health probe mỗi URL | `interval_s`, mặc định 60 giây |
| `dispatch` | 5 giây, tối đa 50 dòng mỗi lần |
| `digests` | kiểm tra mỗi 60 giây, mỗi dự án gửi tối đa một lần mỗi `digest_interval_min` |
| `resolve` | 300 giây |
| `retention` | 3600 giây |

Một vòng lỗi thì ghi log `loop <tên> failed`, chờ lâu dần (tối đa 60 giây) và không làm các vòng khác dừng. Lúc khởi động worker áp migration và ghi cấu hình dự án vào bảng `projects`. Cấu hình sai, hoặc dự án dùng kênh chưa có credential, thì worker thoát ngay với `config error`.

Chạy nhiều worker vẫn an toàn ở các chỗ chính: outbox claim bằng `SKIP LOCKED`, health state bị khoá theo dòng, event trùng bị loại theo `source_id`. Các chỗ còn đua nhau được đánh dấu `ponytail` trong code: đếm trần không khoá (có thể vượt trần một email), hai ingest cùng tạo một issue mới (có thể gửi hai email `NEW`).

## Lưu trữ

Postgres 17, SQL thuần, không ORM. Migration đánh số trong `sql/migrations/`, áp dụng dưới advisory lock nên `api` và `worker` khởi động cùng lúc vẫn an toàn. Query theo khối `-- name: <tên>` trong `sql/queries/<area>.sql`.

Bảng (`sql/migrations/0001_init.sql`): `projects`, `issues`, `events`, `alerts_outbox`, `health_state`, `source_cursors`. Mọi bảng có `project_id`, mọi query của repository lọc theo nó. Ngoại lệ: claim outbox (dispatcher phục vụ mọi dự án), đếm trần tổng, retention của outbox.

`events` là bảng thường có index `(project_id, ts)`, retention bằng `DELETE`. Khi một dự án vượt khoảng 1 triệu event/tháng thì nên phân vùng theo ngày.

## Điểm mở rộng chưa có code

Spec liệt kê thêm các port dưới đây. Chúng chưa được viết vì mới có một hoặc chưa có implementation nào:

- **`LogStore`**: lưu toàn bộ log, kể cả INFO, để tra cứu. Khi làm: thêm protocol vào `src/aiops/core/ports.py`, adapter trong `storage/logstore/` (Loki hoặc ClickHouse), gọi từ `_pull` trong worker và từ route ingest trước khi lọc bằng `should_store`.
- **`Analyzer`**: bước giữa "group" và "policy" (AI tóm tắt nguyên nhân, gom lỗi cùng gốc, phát hiện bất thường). Xem [src/aiops/analyzers/ai/README.md](../src/aiops/analyzers/ai/README.md).
- **`EventStore`**: hiện là các module trong `storage/repositories/`. Chỉ cần protocol khi có kho thứ hai.
- **`Clock`**: thay bằng tham số `now`.

Bảng `jobs` trong spec cũng không có: một process worker chạy mọi vòng lặp, và outbox đã tự khoá dòng.

ai-ops tự log bằng text qua `logging.basicConfig`. Khi lên Fly thì nên đổi sang log JSON.
