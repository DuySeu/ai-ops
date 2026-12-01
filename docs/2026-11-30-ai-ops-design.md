# ai-ops: nền tảng AIOps theo dõi log và cảnh báo lỗi cho nhiều dự án

Ngày: 2026-11-30 · Trạng thái: bản nháp v3, chờ duyệt

## 1. Mục đích và lý do

Chủ dự án muốn **biết lỗi sớm, trước khi user báo**. Hiện các app (đầu tiên là `ai-trip-planner`) chỉ ghi log ra stdout. Không ai đọc số log đó, nên lỗi chỉ lộ ra khi có người dùng phàn nàn.

`ai-ops` không phải công cụ riêng cho một app. Nó là **bộ khung của một nền tảng AIOps** cần phát triển lâu dài, mở rộng theo ba hướng độc lập với nhau:

1. **Nhiều dự án, chạy độc lập.** Mỗi dự án có cấu hình, người nhận, luật, trần cảnh báo, lịch sử lỗi và thời gian giữ dữ liệu riêng. Một dự án gặp sự cố không làm ảnh hưởng dự án khác.
2. **Nhiều nguồn log.** Đầu tiên là Fly.io. Sau đó có thể là Docker, AWS CloudWatch, Kubernetes, hoặc API log của các PaaS khác.
3. **Nhiều kênh cảnh báo.** Đầu tiên là Gmail. Sau đó có thể là Telegram, Slack, webhook.

Ngoài ba hướng trên, cấu trúc phải có sẵn chỗ cho các tính năng AIOps: AI tóm tắt nguyên nhân, gom các lỗi cùng gốc, phát hiện bất thường, và sau này là API/dashboard.

Thành công của lần build đầu: ai-ops chạy local, và khi `ai-trip-planner` trên Fly có lỗi hoặc ngừng phản hồi, chủ dự án nhận email Gmail trong vòng vài phút. Email đủ thông tin để biết lỗi gì, ở đâu, bao nhiêu lần, và hộp thư không bị ngập. Thêm một nguồn log, một kênh cảnh báo hay một dự án mới thì không phải sửa phần lõi.

## 2. Mục tiêu, ngoài phạm vi, điều không được xảy ra

**Mục tiêu của lần build đầu**
- Cấu trúc repo production-ready theo kiến trúc ports/adapters (mục 5). README đầy đủ.
- ai-ops **chạy local** trên máy chủ dự án (docker compose: Postgres + `api` + `worker`). Nó theo dõi `ai-trip-planner` đang chạy thật trên Fly.io.
- Nguồn log `fly` (kiểu **pull** qua API log của Fly) và kênh cảnh báo `gmail` chạy thật.
- Phát hiện: log mức `ERROR`/`CRITICAL`, crash/OOM/restart do nền tảng báo, health check HTTP thất bại.
- Gom lỗi giống nhau thành **issue**, chống spam theo từng dự án, gửi email ngay khi có lỗi mới hoặc lỗi tái phát.
- Lưu **lịch sử sự kiện lỗi** riêng theo dự án trong Postgres, mỗi dự án có retention riêng (mặc định 30 ngày).
- Thêm dự án mới chỉ cần thêm `projects/<tên>.yaml`.
- Sửa `ai-trip-planner` để xuất log JSON (5.8).

**Ngoài phạm vi lần build đầu** (có sẵn chỗ trong cấu trúc, chưa làm)
- Nguồn log khác Fly. Kênh cảnh báo khác Gmail.
- Lưu và tra cứu **toàn bộ** log (cả INFO). Có interface `LogStore`, chưa có adapter.
- Lớp AI và phát hiện bất thường (`analyzers/ai`, `analyzers/anomaly`).
- Dashboard, API quản trị, phân quyền nhiều người dùng.
- Lỗi phía trình duyệt. Database của từng app chỉ được theo dõi gián tiếp qua health check.
- Theo dõi chính ai-ops (xem mục 9: rủi ro đã được chấp nhận).

**Điều không được xảy ra**
- **Hộp thư bị ngập.** 200 email cho cùng một lỗi khiến chủ dự án bỏ qua mọi cảnh báo.
- **Một dự án làm ảnh hưởng dự án khác.** Ví dụ một dự án dùng hết trần email chung, hoặc lỗi của dự án A lẫn vào lịch sử của dự án B.
- **Lõi bị dính vào một nhà cung cấp.** Nếu `core/` import từ Fly, Gmail hay Vector thì việc thêm nguồn hoặc kênh mới sẽ phải sửa lõi.
- **Email lộ bí mật** (API key, mật khẩu, token) hoặc toạ độ của user.
- **ai-ops làm ảnh hưởng app được theo dõi.** ai-ops chết thì các app vẫn chạy bình thường.

## 3. Ràng buộc

- `ai-trip-planner` chạy trên Fly.io, region `sin`, theo `fly.toml` và `frontend/fly.toml` của repo đó:
  - `ai-trip-api` có hai process group: `app` (FastAPI) và `worker` (worker xử lý plan job), chạy cùng một image.
  - `ai-trip-web` là nginx phục vụ bundle tĩnh. Lần build đầu không theo dõi app này.
  - App có `GET /health` (process sống, Fly đang dùng làm health check) và `GET /ready` (DB trả lời).
- Log của trip-planner hiện là text tô màu ANSI ([src/core/logger.py](../../ai-trip-planner/src/core/logger.py)), có các trường ngữ cảnh `request_id`, `trip_id`, `job_id`, `model_id`.
- Trên Fly, log của mọi app trong một organization đi qua luồng NATS nội bộ. Luồng này chỉ đọc được từ trong mạng Fly (qua `fly-log-shipper`/Vector). Vì ai-ops chạy local, lần build đầu **không dùng NATS** mà kéo log qua API log của Fly bằng token chỉ đọc (cách `fly logs` lấy log).
- ai-ops chạy local, nên chỉ hoạt động khi máy chủ dự án đang bật. Đây là đánh đổi chủ dự án chấp nhận cho giai đoạn này.
- Gmail SMTP: tài khoản cá nhân gửi được khoảng 500 email/ngày, cần App Password (phải bật xác minh 2 bước), dùng cổng 587 STARTTLS.
- Đây là dự án cá nhân nên chi phí phải thấp: mỗi process group chạy một machine nhỏ.
- Dùng stack và quy ước giống trip-planner để chủ dự án quen (mục 6).

## 4. Các hướng đã cân nhắc

| Hướng | Cách làm | Được | Mất |
|---|---|---|---|
| **A. Một service chia module theo ports/adapters** ✅ | Một codebase, một image, nhiều process group. Lõi chỉ biết các interface `Source`, `Notifier`, `EventStore`, `LogStore`, `Analyzer`. Mỗi nguồn và mỗi kênh là một adapter riêng | Một chỗ để chạy và debug, cùng kiểu với trip-planner, cần thì tách process ra chạy riêng | Không scale riêng từng phần trong cùng một process |
| B. Microservice + hàng đợi | Collector, processor, notifier tách riêng, nối qua NATS/Redis | Scale độc lập | Phải vận hành 4–5 service và một hàng đợi khi mới có một người dùng |
| C. Vector/OTel Collector làm toàn bộ lớp thu log | Mọi nguồn đều là config của Vector | Ít code thu log, Vector có sẵn nhiều nguồn | Nguồn chỉ có API để pull thì không có chỗ viết, lõi phụ thuộc công cụ bên ngoài |

Ban đầu, khi mục tiêu chỉ là cảnh báo cho trip-planner, chủ dự án chọn hướng A (Vector + service Python). Sau khi mục tiêu mở rộng thành nền tảng, **chủ dự án chọn A và lấy điểm mạnh của C**:

- `Source` là interface của ai-ops. Có hai kiểu adapter:
  - **push**: một collector bên ngoài (Vector) đẩy log vào `POST /ingest/{source}`.
  - **pull**: một worker của ai-ops định kỳ gọi API của nhà cung cấp để kéo log về.
- Vector dùng ở chỗ nó mạnh (Fly NATS, và sau này Docker/k8s/file), nhưng không phải lớp thu log duy nhất.

Hai thay đổi đi kèm: chủ dự án quyết định **dùng Postgres thay cho SQLite**, và kênh cảnh báo là **Gmail thay cho Telegram**.

Sau đó **chủ dự án quyết định chạy ai-ops local trước**, trong khi trip-planner chạy trên Fly. Có hai cách lấy log Fly về máy local:
- **(a) pull qua API log của Fly**: chủ dự án chọn cách này.
- (b) collector Vector trên Fly đẩy về máy local: phải mở máy local ra internet (tunnel), nên bị loại.

Collector Vector (push) vẫn nằm trong cấu trúc, để dùng khi ai-ops lên Fly.

## 5. Thiết kế

### 5.1 Luồng dữ liệu

```
 NGUỒN (adapter)                 LÕI (không biết nhà cung cấp)                     KÊNH (adapter)
 ┌──────────────────┐ pull (lần build đầu)
 │ Fly API log      │◄─ worker fly-puller ─┐
 └──────────────────┘                      │
 ┌──────────────────┐ push (sau, khi lên Fly / Docker)
 │ Vector collector │─► POST /ingest/{src}─┤
 └──────────────────┘                      ▼
                                   parse ─► LogEvent (có project_id)
                                           │
 └──────────────────┘                      ▼
 ┌──────────────────┐                   route: event → project (theo projects/*.yaml)
 │ health probe     │─ worker ─► LogEvent  │
 └──────────────────┘ (synthetic)          ▼
                                    rules: lọc level, ignore theo dự án
                                           ▼
                                    group: fingerprint → Issue  ─► EventStore (Postgres)
                                           ▼
                                    analyzers (giai đoạn 2: ai, anomaly)
                                           ▼
                                    alert policy: ngay / tổng hợp / trần → Alert ─► outbox
                                           ▼
                                    dispatcher (worker) ─ redact ─► Notifier ─► gmail
                                                                              └► (sau) telegram, slack…
```

### 5.2 Mô hình lõi (`core/`)

Lõi là Python thuần: pydantic model và hàm, không có I/O, không import adapter.

- **`LogEvent`**: `project_id`, `source` (`fly`, `health`…), `environment` (`production`, `staging`…), `service` (với Fly là `<app>/<process_group>`, ví dụ `ai-trip-api/worker`), `instance`, `region`, `timestamp`, `level`, `logger`, `file`, `line`, `message`, `exception` (loại + stacktrace), `context` (dict), `raw`.
- **`Issue`**: một nhóm lỗi cùng fingerprint trong một dự án. Có `first_seen`, `last_seen`, `count`, trạng thái `open`/`resolved`, và `reopened_count`.
- **`Alert`**: thứ cần gửi, gồm loại (`new`, `reopened`, `digest`, `down`, `recovered`, `cap_reached`), dự án, nội dung đã render, và người nhận theo từng kênh.
- **Ports** (Protocol): `Source`, `Notifier`, `EventStore`, `LogStore`, `Analyzer`, `Clock`.
- **Pipeline**: `parse → route → rules → group → analyze → alert policy`. Mỗi bước là một hàm thuần, test được mà không cần DB.

### 5.3 Tách biệt giữa các dự án

- Mọi bảng đều có cột `project_id`, mọi truy vấn đều lọc theo nó. Repository trong `storage/` bắt buộc nhận `project_id`.
- Fingerprint = `project_id` + `service` + loại exception + `file` + **tên hàm** nơi phát sinh (không dùng số dòng, để deploy làm lệch dòng không biến mọi issue thành issue mới). Khi không có exception thì dùng message đã chuẩn hoá (bỏ số, UUID, id). Hai dự án không bao giờ dùng chung một issue.
- Trần email/ngày, khoảng tổng hợp, retention và người nhận được cấu hình **theo từng dự án**. Ngoài ra có một trần tổng của cả hệ thống (mặc định 400/ngày) để giữ dưới giới hạn của Gmail. Khi chạm trần tổng, alert `new`/`down` vẫn được ưu tiên hơn `digest`.
- Mỗi dự án được gán vào nguồn theo cấu hình. Log không khớp dự án nào thì bị bỏ, và ai-ops chỉ đếm số dòng bị bỏ để chẩn đoán.

### 5.4 Nguồn log (`sources/`)

Mỗi adapter nằm trong một thư mục riêng, đăng ký qua registry theo tên.

- **`sources/fly`**: một adapter có hai đầu vào, dùng chung một parser.
  - **pull (lần build đầu)**: worker `fly-puller` gọi API log của Fly cho từng app khai báo trong yaml, cách nhau vài giây (mặc định 5 giây), bằng token chỉ đọc. Con trỏ (`next_token`/timestamp cuối) được lưu trong Postgres theo `(project_id, app)`, nên ai-ops khởi động lại sẽ đọc tiếp, không đọc lại từ đầu. Lần chạy đầu chỉ lấy log từ thời điểm hiện tại. Dòng trùng do đọc chồng được loại theo id của dòng log.
  - **Việc đầu tiên của người xây:** viết một spike nhỏ để xác nhận endpoint API log mà `flyctl` đang dùng: URL, cách xác thực, định dạng, phân trang, có trả sự kiện nền tảng (OOM, exit) hay không. Nếu API không dùng được thì phương án dự phòng là chạy `fly logs --json` làm subprocess. Kết quả spike ghi vào `docs/sources/fly.md`.
  - **push (sau)**: `collectors/fly/` (Dockerfile `FROM flyio/log-shipper` + Vector sink tới `POST /ingest/fly` qua HTTPS + Bearer token). Lần build đầu chỉ dựng khung và tài liệu, chưa deploy.
  - Parser lấy `app`, `process group`, `instance`, `region` và dòng log. Dòng JSON (như log của trip-planner sau khi sửa) được đọc theo trường. Dòng text thường được giữ nguyên, level đoán từ nội dung.
  - Adapter nhận ra sự kiện nền tảng của Fly và đổi thành `CRITICAL`: OOM kill, process thoát với exit code khác 0 **ngoài lúc deploy**, crash loop (restart liên tục), health check của Fly thất bại. **Không** cảnh báo các lần dừng/khởi động bình thường: `auto_stop_machines` khi rảnh, restart do deploy, `fly machine stop`. Chúng chỉ được lưu ở mức `INFO`.
  - Mỗi Fly organization có **một collector riêng** (app `ai-ops-collector-<org>`) với read-only token và ingest token riêng. Lần build đầu chỉ có một org.
- **`sources/health`** (pull nội bộ): worker gọi các URL health của từng dự án theo chu kỳ trong yaml. Hỏng N lần liên tiếp thì sinh alert `down`. Thành công lại thì sinh `recovered`, kèm thời gian downtime.
- Thêm nguồn mới: tạo `sources/<tên>/`, viết class theo interface `Source`, đăng ký, viết tài liệu `docs/sources/<tên>.md`. Không sửa `core/`.

### 5.5 Kênh cảnh báo (`notifiers/`)

- **`notifiers/gmail`**: SMTP `smtp.gmail.com:587`, STARTTLS, App Password. Email có cả bản HTML và bản text.
  - Tiêu đề, ví dụ: `[ai-ops][ai-trip-planner][production][ai-trip-api/worker][ERROR] OpenRouterError: 429 (orchestrator.py:142)`. Lỗi tái phát thêm `[REOPENED]`, health dùng `[DOWN]` và `[RECOVERED]`.
  - Thân email gồm: dự án, môi trường, service, instance và region, thời điểm đầu và gần nhất (giờ Việt Nam), số lần, message, stacktrace (cắt bớt khoảng 50 dòng), trường ngữ cảnh, và lệnh gợi ý để xem thêm do adapter nguồn cung cấp (Fly: `fly logs -a <app> -i <instance>`).
- **Outbox**: alert được ghi vào bảng `alerts_outbox` trước, sau đó worker `dispatcher` mới gửi.
  - Gửi lỗi thì thử lại có backoff.
  - Gửi lỗi quá số lần quy định thì đánh dấu `failed` và ghi log. Alert không bị mất khi process khởi động lại.
- **Redact**: luôn chạy trước khi gửi, ở mọi kênh. Che các giá trị trông giống secret (`*_KEY`, `*_TOKEN`, `*_PASSWORD`, `sk-…`, `Bearer …`) và toạ độ `lat`/`lon`.
- Thêm kênh mới: tạo `notifiers/<tên>/`, viết class theo interface `Notifier`, khai báo kênh trong yaml của dự án. Không sửa `core/`.

### 5.6 Chính sách cảnh báo (mặc định, ghi đè được trong yaml từng dự án)

- Issue mới: gửi ngay.
- Lặp lại khi issue còn `open`: không gửi riêng. Gom vào email tổng hợp, tối đa 30 phút một lần mỗi dự án.
- Issue im lặng 24 giờ thì tự chuyển `resolved`. Xuất hiện lại thì gửi ngay với nhãn `REOPENED`.
- Trần 100 email/ngày mỗi dự án. Chạm trần thì gửi một email `cap_reached` rồi dừng đến 00:00 UTC.
- Mức cảnh báo: `ERROR` trở lên, cộng sự kiện nền tảng và health. `WARNING` chỉ được lưu, không gửi email.

### 5.7 Lưu trữ (`storage/`, Postgres)

- Postgres 17, psycopg 3 + pool, SQL thuần. Theo đúng quy ước của trip-planner:
  - Migration là file đánh số trong `sql/migrations/`, áp dụng có advisory lock.
  - Query nằm trong `sql/queries/<area>.sql`.
  - Không dùng ORM.
- Các bảng chính:
  - `projects`: đồng bộ từ yaml lúc khởi động.
  - `issues`
  - `events`: lịch sử sự kiện từ `WARNING` trở lên, theo từng dự án, kèm stacktrace.
  - `alerts_outbox`
  - `health_state`
  - `jobs`: lease bằng `FOR UPDATE SKIP LOCKED`, như trip-planner, không dùng Redis.
- `events` phân vùng (partition) theo ngày để xoá dữ liệu cũ rẻ. Worker `retention` xoá theo `retention_days` của từng dự án.
- `LogStore` (lưu toàn bộ log) mới chỉ là interface, adapter mặc định là `null`. Sau này cắm Loki hoặc ClickHouse vào.

### 5.8 Thay đổi ở `ai-trip-planner` (repo kia)

- [src/core/logger.py](../../ai-trip-planner/src/core/logger.py): thêm `JsonFormatter`, bật bằng biến môi trường `LOG_FORMAT=json` (mặc định vẫn là text màu cho dev).
  - Mỗi bản ghi là một dòng JSON gồm `ts`, `level`, `logger`, `file`, `line`, `msg`, `exc` và các trường của `log_context`.
  - Giữ nguyên quy tắc che toạ độ.
- `fly.toml` của trip-planner: thêm `LOG_FORMAT = "json"` vào `[env]`.
- Không thêm dependency, không gửi log đi đâu.

### 5.9 Process và deploy

**Lần build đầu: chạy local.** `docker-compose.yml` ở root gồm:
- `db`: Postgres 17, volume riêng.
- `api`: FastAPI, cổng 8100 trên `localhost`. Có `/health`, `/ready` và `/ingest/{source}` (cho push sau này, và để `scripts/send_sample.py` bắn log mẫu).
- `worker`: fly-puller, health probe, dispatcher, digest, resolver, retention.
- Migration chạy khi `api`/`worker` khởi động (có lock, chạy lại an toàn), như trip-planner.
- Lệnh: `docker compose up -d --build`. Dev thì chạy `api`/`worker` bằng uvicorn/watchfiles ngoài Docker, giống trip-planner.

**Sau này: lên Fly** (khung có sẵn trong `deploy/fly/`, chưa deploy ở lần build đầu). `deploy/fly/fly.toml` khai báo app `ai-ops` với các process group:
- **`api`**: FastAPI. Gồm `POST /ingest/{source}` và `GET /health`, `GET /ready`. Endpoint ingest **public qua HTTPS**, mỗi collector có Bearer token riêng (so sánh constant-time, xoay vòng được). Lý do: mạng nội bộ của Fly không đi qua được các org khác, và các nguồn push sau này (Docker trên máy khác…) cũng cần gọi từ ngoài vào.
- **`worker`**: một process chạy các vòng lặp định kỳ: health probe, dispatcher của outbox, email tổng hợp, chuyển issue sang `resolved`, retention, và sau này là pull sources.
- `release_command` chạy migration.
- Khi lên Fly thì phải chọn chỗ đặt Postgres riêng (xem mục 11).
- Collector cho Fly là app riêng `ai-ops-collector-<org>`, build từ `collectors/fly/`, mỗi org một app.

Ở môi trường dev: `docker compose` chạy Postgres, `api` và `worker` chạy bằng uvicorn/watchfiles như trip-planner. Có script `scripts/send_sample.py` để đẩy log mẫu vào `/ingest/fly`.

### 5.10 Cấu hình dự án

```yaml
# projects/ai-trip-planner.yaml
id: ai-trip-planner
environments:
  production:
    sources:
      - type: fly
        apps: [ai-trip-api]               # mọi process group của app
    health_checks:
      - url: https://ai-trip-api.fly.dev/ready
        interval_s: 60
        failures_before_alert: 3
notify:
  - channel: gmail
    to_env: ALERT_RECIPIENTS_AI_TRIP_PLANNER   # tên secret chứa địa chỉ, không commit địa chỉ
policy:                                        # trống = dùng mặc định 5.6
  daily_cap: 100
  digest_interval_min: 30
  retention_days: 30
ignore:
  - logger: uvicorn.access
```

File được validate bằng pydantic khi khởi động. Sai cấu hình thì process dừng ngay và báo rõ lỗi, không chạy với cấu hình sai.

### 5.11 Bí mật

Local: secret nằm trong `.env` (có trong `.gitignore`), `.env.example` liệt kê đủ biến. Trên Fly sau này thì đặt bằng `fly secrets set`. Không bao giờ commit secret.

- Local (lần build đầu): `DATABASE_URL`, `FLY_API_TOKEN` (token chỉ đọc: `fly tokens create readonly`), `GMAIL_USER`, `GMAIL_APP_PASSWORD`, `ALERT_RECIPIENTS_<PROJECT>`, `INGEST_TOKENS`.

Khi lên Fly:

- App `ai-ops`: `DATABASE_URL`, `INGEST_TOKENS` (danh sách token của các collector), `GMAIL_USER`, `GMAIL_APP_PASSWORD`, `ALERT_RECIPIENTS_<PROJECT>`.
- App `ai-ops-collector-<org>`: `ORG`, `ACCESS_TOKEN` (`fly tokens create readonly`), `INGEST_TOKEN` (token của collector này, khớp với một token ai-ops chấp nhận).

## 6. Tech stack

| Lớp | Lựa chọn | Lý do |
|---|---|---|
| Ngôn ngữ | Python 3.12 | Giống trip-planner |
| Quản lý package | uv (`pyproject.toml` + `uv.lock`) | Giống trip-planner |
| Web/API | FastAPI + uvicorn | Giống trip-planner |
| Model, validate | pydantic v2, pydantic-settings | Model lõi, settings, schema của yaml |
| Config dự án | YAML (PyYAML) | Dễ đọc, một file mỗi dự án |
| Database | PostgreSQL 17 | Chủ dự án chọn. Nhiều dự án độc lập, có lịch sử và retention |
| Truy cập DB | psycopg 3 + psycopg-pool, SQL thuần, migration đánh số | Giống trip-planner, không ORM |
| Hàng đợi, lịch chạy | Bảng `jobs`/`alerts_outbox` trong Postgres + vòng lặp asyncio trong worker | Không thêm Redis hay broker |
| HTTP client | httpx | Health probe, pull source sau này |
| Email | aiosmtplib + Jinja2 (template HTML/text) | Gửi async, template tách khỏi code |
| Thu log Fly | Lần build đầu: pull qua API log của Fly (httpx). Sau: Vector qua `flyio/log-shipper` | Local không đọc được NATS của Fly |
| Đóng gói | Docker (một image, nhiều process group) | |
| Hạ tầng | Lần build đầu: local bằng Docker Compose. Sau: Fly.io (region `sin`) | Chủ dự án muốn chạy local trước |
| Chất lượng code | ruff (lint + format), mypy strict, pytest (unit + integration với Postgres thật) | Giống trip-planner |
| CI | GitHub Actions: ruff, mypy, pytest với service Postgres | |
| Lớp AI (giai đoạn 2) | Chưa chọn. Dùng lại cách trip-planner gọi LLM (OpenRouter/OpenAI/Bedrock) | Ghi nhận, chưa làm |

## 7. Cấu trúc repo

```
ai-ops/
├── README.md                      # tổng quan, kiến trúc, cài đặt, dev, deploy, thêm dự án/nguồn/kênh, vận hành, rủi ro đã biết
├── pyproject.toml  uv.lock  Dockerfile  docker-compose.yml
├── .env.example  .gitignore  .dockerignore  .editorconfig
├── projects/                      # một yaml mỗi dự án
│   └── ai-trip-planner.yaml
├── src/aiops/
│   ├── core/                      # lõi thuần: không I/O, không import adapter
│   │   ├── models.py              # LogEvent, Issue, Alert, Severity
│   │   ├── ports.py               # Source, Notifier, EventStore, LogStore, Analyzer, Clock
│   │   ├── pipeline.py            # parse → route → rules → group → analyze → policy
│   │   ├── fingerprint.py
│   │   ├── rules.py
│   │   ├── policy.py              # ngay / tổng hợp / trần / resolve / reopen
│   │   └── redact.py
│   ├── config/                    # settings (env), nạp + validate projects/*.yaml
│   ├── sources/
│   │   ├── registry.py
│   │   ├── fly/                   # puller (API log), parser chung, nhận dạng sự kiện nền tảng
│   │   └── health/                # health probe
│   ├── notifiers/
│   │   ├── registry.py
│   │   └── gmail/                 # notifier.py, templates/*.html.j2, *.txt.j2
│   ├── analyzers/
│   │   ├── ai/                    # giai đoạn 2, README.md mô tả hướng đi
│   │   └── anomaly/               # giai đoạn 2
│   ├── storage/
│   │   ├── db.py                  # pool, load_queries
│   │   ├── repositories/          # issues, events, outbox, health_state, jobs, projects
│   │   └── logstore/null.py       # LogStore mặc định
│   ├── api/                       # main.py (app factory), routes/ingest.py, routes/health.py, auth.py
│   ├── workers/                   # main.py + fly_puller, health_probe, dispatcher, digest, resolver, retention
│   └── observability/logging.py   # log JSON của chính ai-ops
├── sql/
│   ├── migrations/0001_init.sql
│   └── queries/*.sql
├── collectors/
│   └── fly/                       # sau này: Dockerfile, fly.toml, vector/ai-ops-sink.toml
├── deploy/
│   └── fly/fly.toml               # sau này: app ai-ops, process group api, worker
├── scripts/                       # migrate.py, send_sample.py
├── tests/
│   ├── unit/                      # core, parser fly, policy, redact, config
│   ├── integration/               # Postgres thật: repositories, pipeline end-to-end, outbox
│   └── fixtures/                  # mẫu payload Vector/Fly, log JSON của trip-planner
├── docs/
│   ├── 2026-11-30-ai-ops-design.md
│   ├── architecture.md
│   ├── adding-a-project.md
│   ├── adding-a-source.md
│   ├── adding-a-notifier.md
│   ├── sources/fly.md
│   ├── notifiers/gmail.md
│   └── runbook.md                 # không nhận được email, outbox kẹt, xoay vòng secret, kiểm tra ai-ops còn sống
└── .github/workflows/ci.yml
```

## 8. Các quyết định đã chốt

- Repo `ai-ops` riêng. Dự án đầu tiên là `ai-trip-planner`. Thiết kế đặt trong `ai-ops/docs` (chủ dự án).
- Mục đích là biết lỗi sớm, trước khi user báo (chủ dự án).
- Đây là bộ khung production cho một nền tảng AIOps đầy đủ: nhiều dự án độc lập, nhiều nguồn log (bắt đầu Fly.io), nhiều kênh cảnh báo (bắt đầu Gmail) (chủ dự án).
- Hướng A (ports/adapters, một service nhiều process group), lấy điểm mạnh của C (Vector làm collector cho nguồn push) (chủ dự án).
- Postgres thay SQLite (chủ dự án).
- Gmail thay Telegram (chủ dự án).
- Lần build đầu làm đến lúc chạy được thật. Xong khi một lỗi thử trên `ai-trip-api` (đang chạy trên Fly) tạo ra email thật (chủ dự án).
- **ai-ops chạy local trước, trip-planner chạy trên Fly. Log Fly được kéo về bằng API (pull)** (chủ dự án).
- Chưa xử lý trường hợp ai-ops tự chết, README ghi đây là rủi ro đã biết (chủ dự án).

**Quyết định của người viết (chủ dự án kiểm tra lại):**
- Chính sách cảnh báo mặc định ở 5.6. Trần theo từng dự án, cộng trần tổng 400 email/ngày.
- Lưu lịch sử sự kiện từ `WARNING` trở lên (mức 1), không lưu toàn bộ log. Retention mặc định 30 ngày.
- Gửi qua outbox để không mất alert khi process khởi động lại.
- Không theo dõi `ai-trip-web` và log Postgres ở lần build đầu.
- Không cảnh báo khi "không nhận được log trong N phút", vì app ít người dùng thì im lặng là bình thường.
- Địa chỉ người nhận đặt trong secret theo từng dự án, không commit.
- Tech stack ở mục 6.
- Fingerprint dùng tên hàm, không dùng số dòng (5.3).
- Dừng/khởi động bình thường của Fly (auto-stop, deploy) không sinh cảnh báo (5.4).
- Khi lên Fly: endpoint ingest public qua HTTPS + token theo collector, mỗi Fly org một collector (5.4, 5.9).
- Puller mặc định 5 giây một lần. Lần đầu chỉ lấy log từ thời điểm hiện tại. `api` local chạy ở cổng 8100 để tránh cổng 8000 của trip-planner.

## 9. Rủi ro đã biết

- **ai-ops chạy local chỉ hoạt động khi máy bật.** Tắt máy hoặc mất mạng thì không có cảnh báo. Khi bật lại, puller đọc tiếp từ con trỏ đã lưu, nhưng API log của Fly chỉ giữ log trong một khoảng ngắn, nên lỗi xảy ra lúc máy tắt lâu có thể bị mất.
- **API log của Fly không phải API được cam kết ổn định** cho việc này. Spike ở 5.4 phải xác nhận trước. Có phương án dự phòng `fly logs --json`.
- **Không ai theo dõi ai-ops (đã chấp nhận).** Nếu `ai-ops` hoặc collector chết thì sẽ không có email nào, và im lặng trông giống "không có lỗi". README có mục "Rủi ro đã biết" ghi rõ điều này, kèm cách tự kiểm tra (`fly status -a ai-ops`, `scripts/send_sample.py` để gửi lỗi thử). Sau này có thể dùng dead man's switch bên ngoài (ví dụ healthchecks.io).
- **Worker của app treo mà không crash** thì không sinh log lỗi. Lần build đầu chỉ bắt được crash và restart.
- **Gmail có thể chặn** khi gửi nhiều. Trần theo dự án và trần tổng giảm rủi ro này.
- **ai-ops dùng chung một Postgres cho mọi dự án.** Tách biệt ở mức dữ liệu (`project_id`), không phải mức hạ tầng.

## 10. Để lại cho người xây

- Chi tiết config Vector (transform, batch, retry) và cách nhận dạng sự kiện nền tảng Fly trong luồng log.
- Schema SQL chi tiết, cách phân vùng `events`, index.
- Thuật toán chuẩn hoá message cho fingerprint.
- Thiết kế template email.
- Kích thước machine, cấu hình CI.
- Cách chính xác để lấy chuỗi kết nối Postgres trên Fly (xem câu hỏi mở bên dưới).

## 11. Câu hỏi còn mở

- **Postgres của ai-ops đặt ở đâu khi lên Fly?** Chưa cần cho lần build đầu, vì local dùng Postgres trong docker compose. Cần một server riêng, không dùng chung với trip-planner: nếu DB đó chết thì ai-ops cũng chết đúng lúc cần báo lỗi. Các lựa chọn: Fly Managed Postgres (tốn phí hằng tháng), một Fly Postgres app tự quản (rẻ, tự vận hành), hoặc Neon/Supabase (có bản miễn phí, nằm ngoài Fly).
