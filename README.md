# ai-ops

**Theo dõi log các app trên Fly.io, gom lỗi thành issue và gửi cảnh báo qua Gmail.**

[![CI](https://github.com/DuySeu/ai-ops/actions/workflows/ci.yml/badge.svg)](https://github.com/DuySeu/ai-ops/actions/workflows/ci.yml)
![Python](https://img.shields.io/badge/python-3.12-blue)
![Postgres](https://img.shields.io/badge/postgres-17-336791)

[Tính năng](#tính-năng) • [Chạy nhanh](#chạy-nhanh-local) • [Cấu hình](#cấu-hình-env) • [Thêm dự án](#cấu-hình-dự-án) • [Dev](#dev) • [Rủi ro](#rủi-ro-đã-biết) • [Tài liệu](#tài-liệu)

Fly.io chỉ giữ log trong thời gian ngắn và không báo khi app lỗi. ai-ops kéo log của các app về, gom những lỗi giống nhau thành một issue, lưu lịch sử vào Postgres và chỉ gửi email khi có lỗi mới, lỗi tái phát hoặc app sập, nên một lỗi lặp nghìn lần vẫn chỉ thành vài email. Mỗi dự án có cấu hình, người nhận, trần email và lịch sử riêng. Dự án đầu tiên là `ai-trip-planner` (app `ai-trip-api`, repo roamly). Hiện ai-ops chạy local bằng Docker Compose.

```text
 NGUỒN (adapter)                 LÕI (không biết nhà cung cấp)                     KÊNH (adapter)
 ┌──────────────────┐ pull (đang dùng)
 │ Fly API log      │◄─ worker fly-puller ─┐
 └──────────────────┘                      │
 ┌──────────────────┐ push (khi lên Fly)   │
 │ Vector collector │─► POST /ingest/{src}─┤
 └──────────────────┘                      ▼
                                   parse ─► LogEvent (có project_id)
                                           ▼
 ┌──────────────────┐                   route: app → dự án (theo projects/*.yaml)
 │ health probe     │─ worker ─► DOWN /    │
 └──────────────────┘   RECOVERED          ▼
                                    rules: WARNING trở lên mới lưu, ignore theo dự án
                                           ▼
                                    group: fingerprint → issue ─► Postgres
                                           ▼
                                    policy: mới / tái phát / tổng hợp → outbox
                                           ▼
                                    dispatcher (worker): trần → redact → Notifier ─► gmail
```

Một email cảnh báo có tiêu đề dạng:

```text
[ai-ops][ai-trip-planner][production][ai-trip-api/app][ERROR] src.planner.errors.PlannerError: ...
[ai-ops][ai-trip-planner][production][ai-trip-api/app][ERROR] [REOPENED] src.planner.errors.PlannerError: ...
[ai-ops][ai-trip-planner][production][DOWN] https://ai-trip-api.fly.dev/ready
[ai-ops][ai-trip-planner][production][RECOVERED] https://ai-trip-api.fly.dev/ready (down 0:03:00)
[ai-ops][ai-trip-planner][DIGEST] 2 issue có lần lặp mới
```

*Mẫu theo `src/notifiers/gmail/render.py`; service là `<app>/<process group>`.*

## Tính năng

Đã có:

- **Kéo log từ Fly**: worker gọi API log của Fly 5 giây một lần cho từng app, đọc tiếp từ cursor lưu trong Postgres. Lần chạy đầu chỉ lấy log từ thời điểm hiện tại.
- **Hiểu log JSON một dòng**: level, logger, file, hàm, traceback, `ctx`. Dòng text thì đoán level theo từ khoá. Xem [cách app nên ghi log](#app-nên-ghi-log-thế-nào).
- **Sự kiện nền tảng của Fly**: exit code khác 0/130/143, OOM, hết số lần restart thành `CRITICAL`. Dừng do deploy hay autostop không sinh cảnh báo.
- **Health probe HTTP**: hỏng 3 lần liên tiếp thì gửi `DOWN`, trả lời lại thì gửi `RECOVERED` kèm thời gian down.
- **Gom lỗi theo fingerprint** (service + loại exception + file + tên hàm, không dùng số dòng): issue mới gửi ngay, lặp lại thì gom vào email tổng hợp 30 phút một lần, im 24 giờ thì tự `resolved`, xuất hiện lại thì gửi `[REOPENED]`.
- **Không spam**: trần 100 email/ngày mỗi dự án, trần tổng 400/ngày. Che secret và toạ độ trước khi gửi.
- **Không mất cảnh báo**: outbox trong Postgres, gửi lỗi thì thử lại có backoff, sau 10 lần (khoảng 2,5 giờ) thì `failed`.
- **Nhận log đẩy vào**: `POST /ingest/fly` cho collector (dùng khi ai-ops lên Fly), có Bearer token.

Giai đoạn 2 (mới có chỗ trong cấu trúc, chưa có code):

- AI tóm tắt nguyên nhân và gom lỗi cùng gốc ([src/analyzers/ai/README.md](src/analyzers/ai/README.md)).
- Phát hiện bất thường (tần suất lỗi tăng đột biến).
- `LogStore`: lưu và tra cứu toàn bộ log, kể cả INFO (Loki hoặc ClickHouse).
- Collector Vector đẩy log từ Fly ([collectors/fly/README.md](collectors/fly/README.md)).
- Chạy ai-ops trên Fly ([deploy/fly/fly.toml](deploy/fly/fly.toml)).

## Yêu cầu

- Docker có Compose.
- uv và Python 3.12 (để chạy script và dev ngoài Docker).
- Tài khoản Gmail đã bật xác minh 2 bước, có App Password ([docs/notifiers/gmail.md](docs/notifiers/gmail.md)).
- Token Fly chỉ đọc: `fly tokens create readonly`.

## Chạy nhanh local

```bash
git clone https://github.com/DuySeu/ai-ops.git && cd ai-ops
cp .env.example .env
```

Điền vào `.env`:

- `FLY_API_TOKEN`: token chỉ đọc. Token bắt đầu bằng `FlyV1` và một khoảng trắng, nên phải để trong ngoặc kép: `FLY_API_TOKEN="FlyV1 fm2_..."`.
- `GMAIL_USER`, `GMAIL_APP_PASSWORD`.
- `ALERT_RECIPIENTS_AI_TRIP_PLANNER`: địa chỉ nhận cảnh báo, nhiều địa chỉ cách nhau bằng dấu phẩy.
- `INGEST_TOKENS`: một chuỗi ngẫu nhiên, ví dụ `python -c "import secrets; print(secrets.token_urlsafe(32))"`.

Chạy:

```bash
docker compose up -d --build
docker compose ps
docker compose logs -f worker
```

- `api` và `worker` tự áp migration khi khởi động.
- API ở <http://localhost:8100> (`/health`, `/ready`). Postgres ở `localhost:15433`, vì Windows giữ dải cổng 5433–5532.
- Thiếu `GMAIL_*` hoặc `ALERT_RECIPIENTS_<PROJECT>` thì worker thoát với `ai-ops worker: config error: ...` và compose khởi động lại liên tục. Xem `docker compose logs worker`.

Gửi một lỗi thử để kiểm tra cả đường đi tới hộp thư:

```bash
PYTHONPATH=src uv run python scripts/send_sample.py
```

```text
200 {"success":true,"data":{"accepted":1,"stored":1,"duplicates":0},"error":null}
```

Trong khoảng 10 giây có email `[ai-ops][ai-trip-planner][production][ai-trip-api/unknown][ERROR] src.planner.errors.PlannerError: ...`. Service là `ai-trip-api/unknown` vì event đẩy vào không có process group. Chạy lại script thì không có email mới (cùng issue), các lần lặp được gom vào email `DIGEST` (mỗi dự án tối đa một email tổng hợp mỗi 30 phút).

Nếu dùng chung venv của Lab, thay `uv run` bằng `UV_PROJECT_ENVIRONMENT=../.venv uv run --no-sync`. Nếu `uv` không có trong `PATH`, gọi bằng đường dẫn đầy đủ tới `uv.exe` (thường nằm trong thư mục `Scripts` của Python).

## Cấu hình `.env`

| Biến | Bắt buộc | Mặc định | Ý nghĩa |
| --- | --- | --- | --- |
| `AIOPS_DB_USER`, `AIOPS_DB_PASSWORD`, `AIOPS_DB_NAME` | có | `aiops` | User, mật khẩu, database Postgres mà compose tạo |
| `AIOPS_DB_PORT` | không | `15433` | Cổng Postgres trên máy host |
| `DATABASE_URL` | có | | Chuỗi kết nối khi chạy ngoài Docker. Trong compose bị ghi đè thành host `db` |
| `FLY_API_TOKEN` | khi có nguồn `fly` | | Token chỉ đọc, gửi nguyên văn trong header `Authorization`. Để trong ngoặc kép |
| `FLY_API_BASE` | không | `https://api.fly.io` | Gốc của API log |
| `GMAIL_USER` | khi có kênh `gmail` | | Địa chỉ Gmail gửi cảnh báo |
| `GMAIL_APP_PASSWORD` | khi có kênh `gmail` | | App Password, không phải mật khẩu tài khoản |
| `ALERT_RECIPIENTS_<PROJECT>` | có | | Người nhận của một dự án, tên biến lấy từ `to_env` trong yaml |
| `INGEST_TOKENS` | khi dùng `/ingest` | rỗng | Các Bearer token cách nhau bằng dấu phẩy. Rỗng thì `/ingest` từ chối mọi request |
| `PROJECTS_DIR` | không | `projects` | Thư mục chứa `*.yaml` |
| `GLOBAL_DAILY_CAP` | không | `400` | Trần email/ngày của cả hệ thống |
| `DISPLAY_TIMEZONE` | không | `Asia/Ho_Chi_Minh` | Múi giờ hiển thị trong email |
| `LOG_LEVEL` | không | `INFO` | Mức log của chính ai-ops |
| `ENVIRONMENT` | không | `dev` | `production` thì log của chính ai-ops ra JSON mỗi dòng một bản ghi, còn lại là text màu. Đọc từ biến môi trường của process: chạy bằng Docker Compose thì ghi trong `.env` là đủ (compose nạp `.env` vào container); chạy ngoài Docker thì phải `export ENVIRONMENT=production` trong shell, vì giá trị trong `.env` không được nạp |

Giá trị có khoảng trắng phải để trong ngoặc kép. Sửa `.env` thì chạy `docker compose up -d api worker`.

## Cấu hình dự án

Mỗi dự án là một file `projects/<id>.yaml`, tên file phải trùng `id`. File được validate khi `api` và `worker` khởi động, sai thì process dừng và báo tên file.

```yaml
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
    to_env: ALERT_RECIPIENTS_AI_TRIP_PLANNER   # tên biến chứa địa chỉ, không ghi địa chỉ vào đây
policy:                                        # bỏ trống thì dùng mặc định
  daily_cap: 100
  digest_interval_min: 30
  retention_days: 30
ignore:
  - logger: uvicorn.access
```

Đủ các trường và giá trị mặc định ở [docs/adding-a-project.md](docs/adding-a-project.md). Thư mục `projects/` được copy vào image, nên sửa yaml xong phải chạy `docker compose up -d --build`.

### App nên ghi log thế nào

ai-ops đọc được log text, nhưng log JSON một dòng cho kết quả tốt hơn nhiều: có level thật, file, hàm, cả traceback trong một dòng và các trường ngữ cảnh như `request_id`. Cách nhanh nhất là dùng module logging chung của Lab (`skillkit/project/logger.py`, cũng là `src/logger.py` ở đây): gọi `setup_logging()` một lần lúc khởi động, rồi đặt `ENVIRONMENT = "production"` trong `[env]` của `fly.toml`. roamly đang làm đúng như vậy.

## Mở rộng

**Thêm dự án.** Tạo `projects/<id>.yaml`, thêm biến người nhận vào `.env`, chạy `docker compose up -d --build`. Một app Fly chỉ thuộc về một dự án. Xem [docs/adding-a-project.md](docs/adding-a-project.md).

**Thêm nguồn log.** Tạo `src/sources/<tên>/` với class theo protocol `PullSource` hoặc `PushParser` trong `src/core/ports.py`, thêm model cấu hình vào `src/config/projects.py`, đăng ký trong `src/sources/registry.py`. Không sửa `core/`. Xem [docs/adding-a-source.md](docs/adding-a-source.md).

**Thêm kênh cảnh báo.** Tạo `src/notifiers/<tên>/` với class theo protocol `Notifier`, đăng ký trong `src/notifiers/registry.py`, thêm credential vào `src/settings.py`. Dự án chọn kênh bằng `notify[].channel`. Xem [docs/adding-a-notifier.md](docs/adding-a-notifier.md).

Kiến trúc và quy tắc giữa các lớp: [docs/architecture.md](docs/architecture.md).

## Dev

`src/` là gốc import: các module được import thẳng theo tên (`from settings import load_settings`, `from storage.db import open_pool`), không có tiền tố package, giống các repo khác trong Lab. Vì vậy mọi lệnh chạy ngoài Docker cần `PYTHONPATH=src`; pytest tự thêm `src` qua `pyproject.toml`.

Chỉ Postgres chạy trong Docker, `api` và `worker` chạy ở terminal. Các lệnh dưới đây dùng venv chung của Lab:

```bash
docker compose up -d db
docker compose stop api worker      # nếu đang chạy, để không trùng cổng 8100 và không chạy hai worker
PYTHONPATH=src UV_PROJECT_ENVIRONMENT=../.venv uv run --no-sync python scripts/migrate.py
```

Mỗi lệnh sau một terminal:

```bash
# API ở http://localhost:8100
PYTHONPATH=src UV_PROJECT_ENVIRONMENT=../.venv uv run --no-sync uvicorn api.main:app_factory --factory --port 8100 --loop asyncio:SelectorEventLoop

# Worker
PYTHONPATH=src UV_PROJECT_ENVIRONMENT=../.venv uv run --no-sync python -m workers.main
```

- Trên Windows, uvicorn cần `--loop asyncio:SelectorEventLoop` vì psycopg async không chạy được trên ProactorEventLoop mặc định. Worker và các script đã tự chọn selector loop.
- Worker chạy local đọc `.env` thật: nó kéo log Fly và gửi email như bản trong Docker.

Test và lint:

```bash
PYTHONPATH=src UV_PROJECT_ENVIRONMENT=../.venv uv run --no-sync pytest -q
PYTHONPATH=src UV_PROJECT_ENVIRONMENT=../.venv uv run --no-sync ruff check src tests scripts
PYTHONPATH=src UV_PROJECT_ENVIRONMENT=../.venv uv run --no-sync ruff format --check src tests scripts
PYTHONPATH=src UV_PROJECT_ENVIRONMENT=../.venv uv run --no-sync mypy src tests scripts
```

- Test trong `tests/integration/` cần Postgres ở `DATABASE_URL`. Chúng tạo và dùng database `<tên>_test` trên cùng server, không động vào database chính. Chỉ chạy unit test: `pytest tests/unit`.
- `tests/unit/core/test_core_imports.py` giữ `core/` thuần: nó không được import module nào khác trong `src/` hay thư viện I/O (`httpx`, `psycopg`, `fastapi`...).
- Thêm dependency: `uv add --no-sync <pkg>` (`--dev` cho tooling), rồi `UV_PROJECT_ENVIRONMENT=../.venv uv sync --inexact`.
- CI ở `.github/workflows/ci.yml` chạy đúng các bước trên với một service Postgres.

## Vận hành

Kiểm tra ai-ops còn sống, không nhận được email, outbox kẹt, chạm trần, xoay vòng secret và các lỗi hay gặp: [docs/runbook.md](docs/runbook.md). Chi tiết nguồn Fly: [docs/sources/fly.md](docs/sources/fly.md).

## Rủi ro đã biết

- **Không ai theo dõi ai-ops.** Nếu `worker` chết hoặc kẹt, sẽ không có email nào, và im lặng trông giống "không có lỗi". Tự kiểm tra định kỳ: `docker compose ps` (cả `api`, `worker`, `db` phải `Up`, `worker` không được `Restarting`), rồi chạy `scripts/send_sample.py` và xem có email về không. Sau này có thể dùng dead man's switch bên ngoài (ví dụ healthchecks.io).
- **ai-ops chỉ chạy khi máy bật.** Tắt máy hoặc mất mạng thì không có cảnh báo. Khi bật lại, puller đọc tiếp từ cursor, mỗi chu kỳ tối đa 10 trang 100 dòng, nhưng Fly chỉ giữ log trong một khoảng ngắn (chưa đo được), nên lỗi lúc máy tắt lâu có thể bị mất. Sau khi bật máy: `docker compose ps`.
- **API log của Fly không được cam kết ổn định.** Endpoint là cái `flyctl` đang dùng (xem [docs/sources/fly.md](docs/sources/fly.md)). Nếu Fly đổi format, puller sẽ lỗi liên tục hoặc không ra event. Kiểm tra: `docker compose logs worker` có dòng `loop fly <dự án>/<app> failed` không, và lỗi thật trên app có tạo email không.
- **Worker của app treo mà không crash thì không phát hiện được.** Không có log lỗi, không có exit. Health probe chỉ gọi URL đã khai báo (`/ready` của process `app`), không biết process `worker` của app có đang làm việc không.
- **Health check của Fly (`has failed`) chỉ được lưu ở mức WARNING.** Fly báo hỏng ở mọi lần boot rồi pass sau vài giây, nên ai-ops không cảnh báo dòng này. App sập thật thì health probe của ai-ops báo `DOWN` sau 3 lần hỏng liên tiếp (khoảng 2–3 phút với chu kỳ 60 giây).
- **Máy mất mạng thì không có cảnh báo, nhưng cũng không báo DOWN nhầm.** Khi health probe không kết nối được, nó thử `https://api.fly.io`; nếu cũng không tới được thì coi là mạng của máy hỏng, ghi warning `local network down?` và không đếm lần hỏng đó.
- **Gmail có thể chặn khi gửi nhiều.** Trần theo dự án và trần tổng giữ dưới giới hạn khoảng 500 email/ngày của tài khoản cá nhân.
- **Mọi dự án dùng chung một Postgres.** Tách biệt ở mức dữ liệu (`project_id` trên mọi bảng), không phải mức hạ tầng.

## Cấu trúc thư mục

```text
ai-ops/
├── README.md
├── pyproject.toml  uv.lock  Dockerfile  docker-compose.yml
├── .env.example  .gitignore  .dockerignore  .editorconfig
├── projects/                      # một yaml mỗi dự án
│   └── ai-trip-planner.yaml
├── src/                           # gốc import (PYTHONPATH=src)
│   ├── settings.py                # biến môi trường (.env)
│   ├── logger.py                  # setup_logging: text màu, JSON khi ENVIRONMENT=production
│   ├── core/                      # lõi thuần: không I/O, không import adapter
│   │   ├── models.py              # Level, LogEvent, ExceptionInfo, Alert, AlertKind
│   │   ├── ports.py               # PullSource, PushParser, Notifier
│   │   ├── fingerprint.py  traceback_parse.py  rules.py  redact.py
│   │   └── policy.py              # mới / tái phát / lặp, trần email
│   ├── config/projects.py         # nạp và validate projects/*.yaml, route app → dự án
│   ├── processing.py              # ingest: lưu event, cập nhật issue, đưa alert vào outbox
│   ├── dispatch.py                # outbox → trần → redact → notifier
│   ├── maintenance.py             # tổng hợp, tự resolve, retention
│   ├── sources/
│   │   ├── registry.py
│   │   ├── fly/                   # client.py (API log + Machines API), parser.py, puller.py
│   │   └── health/probe.py
│   ├── notifiers/
│   │   ├── registry.py
│   │   └── gmail/                 # notifier.py, render.py, templates/alert.{html,txt}.j2
│   ├── analyzers/ai/README.md     # giai đoạn 2
│   ├── storage/
│   │   ├── db.py                  # pool, load_queries, apply_migrations
│   │   └── repositories/          # projects, issues, events, outbox, health_state, cursors
│   ├── api/                       # main.py (app factory), envelope.py, routes/health.py, routes/ingest.py
│   └── workers/main.py            # mọi vòng lặp của worker
├── sql/
│   ├── migrations/0001_init.sql
│   └── queries/*.sql
├── scripts/                       # migrate.py, send_sample.py, fly_logs_spike.py
├── collectors/fly/                # chưa deploy: Dockerfile, fly.toml, vector/ai-ops-sink.toml
├── deploy/fly/fly.toml            # chưa deploy: app ai-ops, process group api và worker
├── tests/
│   ├── unit/                      # core, parser và client Fly, gmail, config, settings
│   ├── integration/               # Postgres thật: repositories, pipeline, puller, probe, outbox, API
│   └── fixtures/fly/              # trang log thật đã xoá dữ liệu nhạy cảm, event NATS mẫu
├── docs/
│   ├── 2026-11-30-ai-ops-design.md  2026-11-30-ai-ops-plan.md
│   ├── architecture.md  adding-a-project.md  adding-a-source.md  adding-a-notifier.md
│   ├── sources/fly.md  notifiers/gmail.md
│   └── runbook.md
└── .github/workflows/ci.yml
```

## Tài liệu

| Tài liệu | Nội dung |
| --- | --- |
| [docs/architecture.md](docs/architecture.md) | Các lớp, luồng dữ liệu, quy tắc import giữa lõi và adapter |
| [docs/adding-a-project.md](docs/adding-a-project.md) | Đủ các trường của `projects/<id>.yaml`, định dạng log ai-ops đọc |
| [docs/adding-a-source.md](docs/adding-a-source.md), [docs/adding-a-notifier.md](docs/adding-a-notifier.md) | Thêm nguồn log, thêm kênh cảnh báo |
| [docs/runbook.md](docs/runbook.md) | Vận hành và xử lý sự cố |
| [docs/sources/fly.md](docs/sources/fly.md), [docs/notifiers/gmail.md](docs/notifiers/gmail.md) | Chi tiết nguồn Fly và kênh Gmail |
| [docs/2026-11-30-ai-ops-design.md](docs/2026-11-30-ai-ops-design.md) | Spec gốc (ghi chép lịch sử, đường dẫn trong đó là cấu trúc cũ `src/aiops/`) |

## Đóng góp

Mở issue hoặc pull request trên [GitHub](https://github.com/DuySeu/ai-ops). Trước khi gửi PR, chạy đủ test, ruff và mypy như ở mục [Dev](#dev); CI chạy lại đúng các bước đó.

## Giấy phép

Repo chưa có file `LICENSE`.
