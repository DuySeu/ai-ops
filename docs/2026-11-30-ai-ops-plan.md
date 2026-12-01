# ai-ops v1 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** ai-ops chạy local, kéo log của `ai-trip-api` trên Fly.io về, gom lỗi thành issue theo từng dự án, lưu lịch sử vào Postgres, và gửi cảnh báo qua Gmail. Repo có cấu trúc production-ready và README đầy đủ.

**Architecture:** Một codebase Python (`src/aiops`), một image, hai process: `api` (FastAPI) và `worker` (các vòng lặp asyncio). Lõi `core/` là code thuần không I/O. Nguồn log (`sources/`) và kênh cảnh báo (`notifiers/`) là adapter đăng ký qua registry. Lưu trữ dùng Postgres với SQL thuần, mọi bảng có `project_id`. Alert đi qua bảng outbox rồi dispatcher mới gửi.

**Tech Stack:** Python 3.12, uv, FastAPI + uvicorn, pydantic v2 + pydantic-settings, PyYAML, psycopg 3 (async) + psycopg-pool, httpx, aiosmtplib, Jinja2, Postgres 17 (docker compose), ruff, mypy strict, pytest + pytest-asyncio.

**Spec:** [docs/2026-11-30-ai-ops-design.md](2026-11-30-ai-ops-design.md) (v3, đã duyệt)

## Global Constraints

- Repo root là `C:\Users\Admin\Documents\ai-ops`. Mọi lệnh chạy từ đó, trừ Task 13 chạy từ `ai-trip-planner`.
- Dùng chung Lab venv `../.venv` giống trip-planner: không tạo `./.venv`. Mọi lệnh Python có dạng `UV_PROJECT_ENVIRONMENT=../.venv uv run <cmd>` (dưới đây viết tắt là `RUN <cmd>`). Thêm dependency bằng `uv add --no-sync <pkg>` (`--dev` cho tooling), rồi `UV_PROJECT_ENVIRONMENT=../.venv uv sync --inexact`.
- Python `>=3.12`. `from __future__ import annotations` ở đầu mọi module. Import tuyệt đối từ `aiops.` (layout `src/`, `pythonpath = ["src", "."]`).
- ruff: `line-length = 100`, `target-version = "py312"`, `select = ["E","W","F","I","B","C4","UP","SIM"]`, `ignore = ["E501"]`, `quote-style = "double"`. mypy `strict = true`, `mypy_path = "src"`.
- **`core/` không import gì từ `sources/`, `notifiers/`, `storage/`, `api/`, `workers/`, httpx, psycopg, aiosmtplib.** Có một test kiểm tra điều này (Task 3).
- Mọi query của repository đều nhận `project_id` và lọc theo nó, trừ các query toàn cục được nêu rõ (đếm trần tổng, retention của outbox).
- SQL: migration đánh số trong `sql/migrations/NNNN_<tên>.sql`, query đặt trong `sql/queries/<area>.sql` thành từng khối `-- name: <query_name>`, không dùng ORM. Cột kiểu enum dùng `text` + `CHECK`.
- Chạy script/lệnh Python local cần `PYTHONPATH=src`. psycopg async cần selector event loop trên Windows: `asyncio.run(main(), loop_factory=asyncio.SelectorEventLoop)`.
- Giá trị mặc định chốt trong spec: health probe 60 giây, timeout 10 giây, báo sau 3 lần hỏng liên tiếp; gửi tổng hợp mỗi 30 phút mỗi dự án; tự resolve sau 24 giờ; trần 100 email/ngày mỗi dự án; trần tổng 400/ngày; retention 30 ngày; puller 5 giây; cổng `api` local 8100; Gmail `smtp.gmail.com:587` STARTTLS; stacktrace trong email tối đa 50 dòng; thời gian trong email theo giờ `Asia/Ho_Chi_Minh`; ngày của trần tính theo 00:00 UTC.
- Email phải chạy qua `redact()` trước khi gửi, ở mọi kênh.
- Secret chỉ để trong `.env` (có trong `.gitignore`). Không bao giờ commit địa chỉ người nhận hay token.
- Style comment: mỗi hàm có một dòng comment ngắn ở trên. Mỗi route có comment `# METHOD /path - Mô tả` ngay trên decorator. Response dùng envelope `ApiResponse[T]` (`success`, `data`, `error`).
- Không commit, không có bước commit trong kế hoạch. Chủ dự án tự review và commit. ai-ops chưa là git repo: chủ dự án tự `git init`.

## Điểm lệch so với spec (người viết kế hoạch quyết định, theo quy tắc YAGNI)

- **Không viết các protocol `EventStore`, `LogStore`, `Analyzer`, `Clock`.** Mỗi cái chỉ có đúng một implementation hoặc chưa có cái nào. Các điểm mở rộng này được mô tả trong `docs/architecture.md`. Thời gian được truyền vào dưới dạng tham số `now: datetime` để test được. Chỉ `Notifier`, `PullSource`, `PushParser` là protocol, vì spec yêu cầu thêm nguồn/kênh mà không sửa lõi.
- **Không có bảng `jobs`.** Một process worker chạy các vòng lặp. Dispatcher claim outbox bằng `FOR UPDATE SKIP LOCKED`, nên chạy nhiều worker vẫn an toàn.
- **`events` là bảng thường**, có index `(project_id, ts)`, retention bằng `DELETE`. `# ponytail: partition theo ngày khi một dự án vượt khoảng 1 triệu event/tháng.`
- **ai-ops tự log bằng text qua `logging.basicConfig`**, không có module `observability/`. Thêm log JSON khi ai-ops lên Fly.
- **`analyzers/ai/`, `collectors/fly/`, `deploy/fly/`** chỉ chứa README hoặc file cấu hình đúng như spec nói "khung + tài liệu", không có code Python.

## Review Focus

1. **Đọc chồng hoặc khởi động lại puller.** Dòng log trùng `source_id` không được đếm lần hai, không tạo event thứ hai và không gửi alert lần hai. Test ở Task 6: `test_duplicate_source_id_is_ignored`.
2. **Dòng log lỗi định dạng.** JSON hỏng, dòng không phải JSON, hoặc dòng dài hơn 64 KB: vẫn được lưu dưới dạng text (cắt `raw` còn 16 KB), không làm puller crash. Test ở Task 7: `test_parse_malformed_and_huge_lines`.
3. **Gmail lỗi xác thực hoặc SMTP sập.** Outbox thử lại có backoff, sau 10 lần (khoảng 2,5 giờ) thì `failed`. Dự án khác và các alert khác vẫn được xử lý. Test ở Task 9: `test_send_failure_backs_off_then_fails`.
4. **Fly API trả 401/429/5xx hoặc timeout.** Puller giữ nguyên cursor, ghi log, chờ lâu dần (tối đa 60 giây), và các puller khác vẫn chạy. Test ở Task 7: `test_puller_keeps_cursor_on_http_error`.
5. **Deploy hoặc auto-stop làm mọi machine dừng rồi khởi động lại.** Exit code 0/130/143 không tạo alert nào. Test ở Task 7: `test_planned_stops_are_info`.

---

## File Structure

```
ai-ops/
├── README.md                         # Task 14
├── pyproject.toml  uv.lock           # Task 2
├── Dockerfile  .dockerignore         # Task 12
├── docker-compose.yml                # Task 2 (db), Task 12 (api, worker)
├── .env.example  .gitignore  .editorconfig        # Task 2
├── projects/ai-trip-planner.yaml     # Task 4
├── src/aiops/
│   ├── __init__.py
│   ├── settings.py                   # Task 2: env typed loader
│   ├── core/
│   │   ├── models.py                 # Task 3: Level, ExceptionInfo, LogEvent, AlertKind, Alert
│   │   ├── fingerprint.py            # Task 3
│   │   ├── traceback_parse.py        # Task 3
│   │   ├── rules.py                  # Task 3
│   │   ├── redact.py                 # Task 3
│   │   ├── policy.py                 # Task 6: quyết định new/reopened/digest, trần
│   │   └── ports.py                  # Task 3: PullSource, PushParser, Notifier
│   ├── config/projects.py            # Task 4: ProjectConfig + load_projects + route_app
│   ├── storage/
│   │   ├── db.py                     # Task 5: open_pool, load_queries, apply_migrations
│   │   └── repositories/{projects,issues,events,outbox,health_state,cursors}.py   # Task 5
│   ├── processing.py                 # Task 6: ingest_events (pipeline có DB)
│   ├── sources/
│   │   ├── registry.py               # Task 7
│   │   ├── fly/{client.py,parser.py,puller.py}   # Task 7
│   │   └── health/probe.py           # Task 8
│   ├── notifiers/
│   │   ├── registry.py               # Task 9
│   │   └── gmail/{notifier.py,render.py,templates/alert.html.j2,templates/alert.txt.j2}  # Task 9
│   ├── dispatch.py                   # Task 9: outbox → redact → notifier
│   ├── maintenance.py                # Task 10: digest, resolver, retention
│   ├── workers/main.py               # Task 10
│   ├── api/{main.py,envelope.py,routes/health.py,routes/ingest.py}   # Task 11
│   └── analyzers/ai/README.md        # Task 14
├── sql/migrations/0001_init.sql      # Task 5
├── sql/queries/*.sql                 # Task 5
├── scripts/{migrate.py,send_sample.py,fly_logs_spike.py}   # Task 5, 12, 1
├── collectors/fly/{Dockerfile,fly.toml,vector/ai-ops-sink.toml}   # Task 14
├── deploy/fly/fly.toml               # Task 14
├── tests/unit/…  tests/integration/…  tests/fixtures/fly/…
├── docs/{architecture.md,adding-a-project.md,adding-a-source.md,adding-a-notifier.md,
│         sources/fly.md,notifiers/gmail.md,runbook.md}   # Task 1 (sources/fly.md), Task 14
└── .github/workflows/ci.yml          # Task 14
```

---

### Task 1: Spike: xác nhận API log của Fly (đây là cổng chặn, làm trước tiên)

**Files:**
- Create: `scripts/fly_logs_spike.py` (dùng một lần, giữ lại để tham khảo)
- Create: `tests/fixtures/fly/logs_page_app.json`, `tests/fixtures/fly/logs_page_platform.json`
- Create: `docs/sources/fly.md`

**Cần có từ chủ dự án:** `ai-trip-api` đã deploy trên Fly, và một token chỉ đọc (`fly tokens create readonly`) đặt trong `.env` với tên `FLY_API_TOKEN`.

- [ ] **Step 1:** Viết `scripts/fly_logs_spike.py <app>`. Script gọi `GET https://api.fly.io/api/v1/apps/<app>/logs` (kèm `?next_token=` khi có) với header `Authorization: Bearer $FLY_API_TOKEN`. In status và JSON thô, sau đó lặp 3 lần, mỗi lần cách 5 giây, dùng `next_token` của lần trước.
- [ ] **Step 2:** Chạy script trong lúc làm những việc sau để sinh sự kiện nền tảng:
  - `fly machine restart <id> -a ai-trip-api`
  - `fly deploy` (hoặc `fly machine stop`)
  - một request làm API log ERROR
  
  Chạy: `RUN python scripts/fly_logs_spike.py ai-trip-api > /tmp/out.json`. Kết quả mong đợi: HTTP 200 và có các dòng log.
- [ ] **Step 3:** Ghi vào `docs/sources/fly.md` các mục sau, mỗi mục là một sự thật đã quan sát được:
  - URL và header xác thực. Nếu `Bearer` bị từ chối thì thử `FlyV1 <token>` và ghi lại cách nào chạy được.
  - Đường dẫn JSON của: id dòng, timestamp, message, level, instance, region, provider (`app` / `runner` / `proxy`…). Có trường process group không?
  - Cách phân trang bằng `next_token`. Lần gọi đầu không có token thì trả về backlog dài bao lâu?
  - Chuỗi message chính xác của các sự kiện: exit (kèm code), restart, hết số lần restart, health check thất bại. Riêng OOM: ghi chuỗi đã biết từ tài liệu Fly nếu không tái hiện được.
- [ ] **Step 4:** Lưu một trang dòng log của app và một trang có sự kiện nền tảng thành hai file fixture ở trên. Trước khi lưu, xoá token và IP cá nhân khỏi fixture.
- [ ] **Step 5 (quyết định):**
  - Nếu API dùng được: Task 7 theo đúng các trường đã ghi.
  - Nếu API không dùng được: dừng lại, báo chủ dự án, và chuyển `FlyLogsClient` sang chạy `fly logs --json -a <app>` dạng subprocess. Interface `fetch` của Task 7 giữ nguyên.
  - Nếu log không có process group: Task 7 lấy process group qua Machines API `GET https://api.machines.dev/v1/apps/<app>/machines`, trường `config.metadata.fly_process_group`, map theo machine id (chính là `instance`).

### Task 2: Khung repo, tooling, settings

**Files:**
- Create: `pyproject.toml`, `.gitignore` (`.env`, `__pycache__/`, `.pytest_cache/`, `.ruff_cache/`, `.mypy_cache/`, `.venv`), `.editorconfig`, `.env.example`, `docker-compose.yml` (chỉ service `db`)
- Create: `src/aiops/__init__.py`, `src/aiops/settings.py`
- Test: `tests/unit/test_settings.py`

**Interfaces:**
- Produces: `class Settings(BaseSettings)` với các trường:
  - `database_url: str`
  - `fly_api_token: SecretStr | None = None`
  - `fly_api_base: str = "https://api.fly.io"`
  - `gmail_user: str | None = None`
  - `gmail_app_password: SecretStr | None = None`
  - `ingest_tokens: list[str] = []` (đọc từ chuỗi phân tách bằng dấu phẩy)
  - `projects_dir: Path = Path("projects")`
  - `global_daily_cap: int = 400`
  - `display_timezone: str = "Asia/Ho_Chi_Minh"`
  - `log_level: str = "INFO"`
  
  Đọc `.env`. Cung cấp `load_settings() -> Settings`.

- [ ] **Step 1:** `pyproject.toml`:
  - `name = "ai-ops"`, `requires-python = ">=3.12"`.
  - deps: `fastapi`, `uvicorn[standard]`, `pydantic>=2.9`, `pydantic-settings`, `pyyaml`, `psycopg[binary,pool]`, `httpx`, `aiosmtplib`, `jinja2`.
  - dev: `pytest`, `pytest-asyncio`, `ruff`, `mypy`, `types-PyYAML`.
  - `[tool.uv] package = false`.
  - `[tool.pytest.ini_options] pythonpath = ["src", "."]`, `testpaths = ["tests"]`, `asyncio_mode = "auto"`, `markers = ["integration: cần Postgres từ DATABASE_URL"]`.
  - Cấu hình ruff và mypy theo Global Constraints.
- [ ] **Step 2:** `docker-compose.yml` service `db`: `postgres:17-alpine`, `POSTGRES_USER/PASSWORD/DB` lấy từ `.env` (`AIOPS_DB_USER`, `AIOPS_DB_PASSWORD`, `AIOPS_DB_NAME`), cổng host `${AIOPS_DB_PORT:-15433}:5432` (tránh 5432 của trip-planner), volume `aiops-db-data`, healthcheck `pg_isready`. `.env.example` liệt kê mọi biến của `Settings` và `AIOPS_DB_*`, mỗi biến có một dòng comment. `DATABASE_URL=postgresql://aiops:aiops@localhost:15433/aiops`.
- [ ] **Step 3: Viết test fail**

```python
def test_ingest_tokens_split_on_comma(monkeypatch):
    monkeypatch.setenv("DATABASE_URL", "postgresql://x")
    monkeypatch.setenv("INGEST_TOKENS", "a, b")
    assert load_settings().ingest_tokens == ["a", "b"]

def test_defaults(monkeypatch):
    monkeypatch.setenv("DATABASE_URL", "postgresql://x")
    s = load_settings()
    assert s.global_daily_cap == 400
    assert s.display_timezone == "Asia/Ho_Chi_Minh"

def test_missing_database_url_fails(monkeypatch):
    monkeypatch.delenv("DATABASE_URL", raising=False)
    with pytest.raises(ValidationError):
        Settings(_env_file=None)
```

- [ ] **Step 4:** Chạy `RUN pytest tests/unit/test_settings.py -v`. Kết quả mong đợi: FAIL (ImportError).
- [ ] **Step 5:** Viết `Settings` và `load_settings` trong `src/aiops/settings.py`. `ingest_tokens` dùng `NoDecode` + validator tách chuỗi theo dấu phẩy.
- [ ] **Step 6:** Chạy lại lệnh ở Step 4. Kết quả mong đợi: PASS. Sau đó `docker compose up -d db` phải cho trạng thái healthy.

### Task 3: Lõi thuần: models, traceback, fingerprint, rules, redact, ports

**Files:**
- Create: `src/aiops/core/{__init__,models,traceback_parse,fingerprint,rules,redact,ports}.py`
- Test: `tests/unit/core/{test_traceback_parse,test_fingerprint,test_rules,test_redact,test_core_imports}.py`

**Interfaces:**
- Produces (`core/models.py`, pydantic `frozen=True`):
  - `class Level(IntEnum)`: `DEBUG=10, INFO=20, WARNING=30, ERROR=40, CRITICAL=50`. Có `@classmethod parse(cls, name: str | None) -> Level | None`, nhận `WARN` thành WARNING và `FATAL` thành CRITICAL, không phân biệt hoa thường.
  - `class ExceptionInfo`: `type: str`, `message: str`, `stacktrace: str`, `file: str | None`, `function: str | None`.
  - `class LogEvent`:
    - `project_id: str`, `source: str`, `environment: str`, `service: str`
    - `instance: str | None`, `region: str | None`
    - `timestamp: datetime` (có tz), `level: Level`
    - `logger: str | None`, `file: str | None`, `line: int | None`, `function: str | None`
    - `message: str`, `exception: ExceptionInfo | None`
    - `context: dict[str, str]`, `raw: str`
    - `source_id: str | None`, `hint: str | None` (lệnh xem thêm)
    - `platform_kind: str | None` (`"oom"`, `"exit"`, `"restart_limit"`, `"health_check"`)
  - `class AlertKind(StrEnum)`: `NEW="new", REOPENED="reopened", DIGEST="digest", DOWN="down", RECOVERED="recovered", CAP_REACHED="cap_reached"`.
  - `class Alert`: `project_id: str`, `kind: AlertKind`, `payload: dict[str, Any]` (dữ liệu để render, kiểu JSON-able).
- `core/traceback_parse.py`: `parse_python_traceback(text: str) -> ExceptionInfo | None`. Lấy frame `File "...", line N, in func` **cuối cùng** làm file/function. Dòng cuối có dạng `Type: message` (hoặc chỉ `Type`).
- `core/fingerprint.py`:
  - `normalize_message(message: str) -> str`: thay UUID bằng `<uuid>`, chuỗi hex dài từ 8 ký tự bằng `<hex>`, dãy số bằng `<n>`, rồi cắt còn 200 ký tự.
  - `fingerprint(event: LogEvent) -> str`: sha1 hex.
    - Có exception: `project_id|service|exc.type|exc.file|exc.function`.
    - Không có exception nhưng có `platform_kind`: `project_id|service|platform:<kind>`.
    - Còn lại: `project_id|service|logger|normalize_message(message)`.
  - `issue_title(event: LogEvent) -> str`: `"{type}: {message}"` cắt còn 120 ký tự, kèm `" ({file}:{function})"` khi có. Không có exception thì dùng message cắt còn 120.
- `core/rules.py`:
  - `@dataclass(frozen=True) class IgnoreRule`: `logger: str | None`, `message_regex: re.Pattern[str] | None`.
  - `is_ignored(event: LogEvent, rules: Sequence[IgnoreRule]) -> bool`.
  - `should_store(event, rules) -> bool`: `level >= WARNING` và không bị ignore.
  - `should_alert(event) -> bool`: `level >= ERROR`.
- `core/redact.py`: `redact(text: str) -> str`, và `redact_payload(value: Any) -> Any` (đệ quy qua dict/list/str). Các mẫu cần che:
  - `(?i)\b(\w*(?:key|token|password|secret))\s*[=:]\s*\S+` thành `\1=***`
  - `sk-[A-Za-z0-9_-]{10,}` thành `sk-***`
  - `(?i)bearer\s+[A-Za-z0-9._~+/=-]+` thành `Bearer ***`
  - `(lat|lon|latitude|longitude)=[^&\s"]+` thành `\1=*`
  - `postgres(?:ql)?://[^@\s]+@` thành `postgresql://***@`
- `core/ports.py` (Protocol):
  - `PullSource`: `name: str`, `interval_s: float`, `async def poll(self) -> Sequence[LogEvent]`, `async def commit(self) -> None` (lưu cursor, worker gọi sau khi ingest xong).
  - `PushParser`: `name: str`, `def parse(self, payload: Any) -> Sequence[LogEvent]`. Payload không hợp lệ thì raise `ValueError`.
  - `Notifier`: `channel: str`, `async def send(self, alert: Alert, recipients: Sequence[str]) -> None`. Gửi lỗi thì raise `NotifyError(Exception)`, lớp này định nghĩa trong `ports.py`.

- [ ] **Step 1: Viết test fail**

```python
TB = '''Traceback (most recent call last):
  File "/app/src/api/routes/chat.py", line 40, in post_message
    reply = orchestrate(msg)
  File "/app/src/orchestration/orchestrator.py", line 142, in route
    raise OpenRouterError("429 Too Many Requests")
models.errors.OpenRouterError: 429 Too Many Requests'''

def test_parse_takes_last_frame():
    info = parse_python_traceback(TB)
    assert info.type == "models.errors.OpenRouterError"
    assert info.message == "429 Too Many Requests"
    assert info.file == "/app/src/orchestration/orchestrator.py"
    assert info.function == "route"

def test_parse_non_traceback_is_none():
    assert parse_python_traceback("just text") is None

def test_fingerprint_ignores_line_number():
    a = make_event(exception=info_with(file="o.py", function="route"), line=10)
    b = make_event(exception=info_with(file="o.py", function="route"), line=99)
    assert fingerprint(a) == fingerprint(b)

def test_fingerprint_differs_by_project_and_service():
    e = make_event()
    assert fingerprint(e) != fingerprint(e.model_copy(update={"project_id": "other"}))
    assert fingerprint(e) != fingerprint(e.model_copy(update={"service": "ai-trip-api/app"}))

def test_normalize_message_strips_ids():
    m = "trip 123 job 9f1c2e3a-0000-4000-8000-000000000000 failed after 45s"
    assert normalize_message(m) == "trip <n> job <uuid> failed after <n>s"

def test_should_store_and_alert_levels():
    assert not should_store(make_event(level=Level.INFO), [])
    assert should_store(make_event(level=Level.WARNING), [])
    assert not should_alert(make_event(level=Level.WARNING))
    assert should_alert(make_event(level=Level.ERROR))

def test_ignore_by_logger_and_regex():
    rules = [IgnoreRule(logger="uvicorn.access", message_regex=None),
             IgnoreRule(logger=None, message_regex=re.compile("client disconnected"))]
    assert is_ignored(make_event(logger="uvicorn.access"), rules)
    assert is_ignored(make_event(message="x client disconnected"), rules)
    assert not is_ignored(make_event(), rules)

def test_redact_secrets():
    s = redact("OPENROUTER_API_KEY=sk-or-abcdefghijk Authorization: Bearer eyJabc.def "
               "url=postgresql://u:p@db:5432/x lat=21.02&lon=105.8")
    assert "sk-or-abcdefghijk" not in s and "eyJabc" not in s and "u:p@" not in s
    assert "lat=*" in s and "lon=*" in s

def test_redact_payload_recurses():
    assert redact_payload({"a": ["token=abc"]}) == {"a": ["token=***"]}

def test_core_imports_no_adapters():
    # Mọi module trong aiops.core chỉ import stdlib, pydantic, aiops.core
    for path in Path("src/aiops/core").glob("*.py"):
        tree = ast.parse(path.read_text())
        names = {n.module or "" for n in ast.walk(tree) if isinstance(n, ast.ImportFrom)}
        names |= {a.name for n in ast.walk(tree) if isinstance(n, ast.Import) for a in n.names}
        bad = {n for n in names if n.split(".")[0] in {"httpx", "psycopg", "aiosmtplib", "fastapi"}
               or (n.startswith("aiops.") and not n.startswith("aiops.core"))}
        assert not bad, f"{path}: {bad}"
```

`make_event(**overrides)` và `info_with(**overrides)` là hàm dựng trong `tests/factories.py`, có giá trị mặc định: `project_id="p1"`, `service="ai-trip-api/worker"`, `level=Level.ERROR`, `message="boom"`, `timestamp=datetime(2026,11,30,tzinfo=UTC)`, các trường còn lại là `None` hoặc rỗng.

- [ ] **Step 2:** Chạy `RUN pytest tests/unit/core -v`. Kết quả mong đợi: FAIL (ImportError).
- [ ] **Step 3:** Viết các module theo Interfaces.
- [ ] **Step 4:** Chạy lại lệnh ở Step 2 và `RUN mypy src/aiops/core`. Kết quả mong đợi: PASS, mypy không có lỗi.

### Task 4: Cấu hình dự án (`projects/*.yaml`)

**Files:**
- Create: `src/aiops/config/__init__.py`, `src/aiops/config/projects.py`, `projects/ai-trip-planner.yaml`
- Test: `tests/unit/test_projects_config.py`

**Interfaces:**
- Consumes: `IgnoreRule` (Task 3).
- Produces (pydantic, `extra="forbid"`):
  - `FlySourceConfig`: `type: Literal["fly"]`, `apps: list[str]` (ít nhất 1 phần tử), `poll_interval_s: float = 5`.
  - `SourceConfig = Annotated[FlySourceConfig, Field(discriminator="type")]`. Sau này thêm nguồn mới thì mở rộng union này.
  - `HealthCheckConfig`: `url: HttpUrl`, `interval_s: float = 60`, `timeout_s: float = 10`, `failures_before_alert: int = 3`.
  - `EnvironmentConfig`: `sources: list[SourceConfig] = []`, `health_checks: list[HealthCheckConfig] = []`.
  - `NotifyConfig`: `channel: str`, `to_env: str`.
  - `PolicyConfig`: `daily_cap: int = 100`, `digest_interval_min: int = 30`, `retention_days: int = 30`, `resolve_after_h: int = 24`.
  - `IgnoreConfig`: `logger: str | None`, `message_regex: str | None`. Phải có ít nhất một trường, regex phải compile được. Có `to_rule() -> IgnoreRule`.
  - `ProjectConfig`: `id: str` (pattern `^[a-z0-9][a-z0-9-]{1,62}$`), `environments: dict[str, EnvironmentConfig]` (ít nhất 1), `notify: list[NotifyConfig]` (ít nhất 1), `policy: PolicyConfig = PolicyConfig()`, `ignore: list[IgnoreConfig] = []`.
  - `class ConfigError(Exception)`.
  - `load_projects(projects_dir: Path, env: Mapping[str, str], channels: Collection[str]) -> dict[str, ProjectConfig]`.
  - `recipients(project: ProjectConfig, channel: str, env: Mapping[str, str]) -> list[str]`: tách theo dấu phẩy, bỏ khoảng trắng.
  - `route_app(projects: Mapping[str, ProjectConfig], source: str, app: str) -> tuple[str, str] | None`: trả về `(project_id, environment)`.

- [ ] **Step 1:** Tạo `projects/ai-trip-planner.yaml`, đúng nội dung như spec 5.10. Bỏ `message_regex`, chỉ giữ ignore `uvicorn.access`.
- [ ] **Step 2: Viết test fail** (`write_yaml(tmp_path, name, text)` là helper của test)

```python
ENV = {"ALERT_RECIPIENTS_AI_TRIP_PLANNER": "a@gmail.com, b@gmail.com"}

def test_loads_repo_project_file():
    projects = load_projects(Path("projects"), ENV, channels={"gmail"})
    p = projects["ai-trip-planner"]
    assert p.environments["production"].sources[0].apps == ["ai-trip-api"]
    assert p.policy.daily_cap == 100
    assert recipients(p, "gmail", ENV) == ["a@gmail.com", "b@gmail.com"]

def test_file_name_must_match_id(tmp_path): ...       # ConfigError chứa tên file
def test_unknown_channel_fails(tmp_path): ...          # channel "slack" khi channels={"gmail"} -> ConfigError
def test_missing_recipient_env_fails(tmp_path): ...    # to_env không có hoặc rỗng -> ConfigError chứa tên biến
def test_same_app_in_two_projects_fails(tmp_path): ... # -> ConfigError
def test_bad_regex_fails(tmp_path): ...                # message_regex "(" -> ConfigError
def test_unknown_key_fails(tmp_path): ...              # extra="forbid"

def test_route_app():
    projects = load_projects(Path("projects"), ENV, channels={"gmail"})
    assert route_app(projects, "fly", "ai-trip-api") == ("ai-trip-planner", "production")
    assert route_app(projects, "fly", "nope") is None
```

- [ ] **Step 3:** Chạy `RUN pytest tests/unit/test_projects_config.py -v`. Kết quả mong đợi: FAIL.
- [ ] **Step 4:** Viết `config/projects.py`. Mọi lỗi pydantic hoặc YAML đều được bọc thành `ConfigError(f"{path.name}: {detail}")`.
- [ ] **Step 5:** Chạy lại lệnh ở Step 3. Kết quả mong đợi: PASS.

### Task 5: Lưu trữ: migration, pool, repositories

**Files:**
- Create: `sql/migrations/0001_init.sql`, `sql/queries/{projects,issues,events,outbox,health_state,cursors}.sql`
- Create: `src/aiops/storage/__init__.py`, `src/aiops/storage/db.py`, `src/aiops/storage/repositories/{__init__,projects,issues,events,outbox,health_state,cursors}.py`, `scripts/migrate.py`
- Test: `tests/integration/conftest.py`, `tests/integration/test_repositories.py`

**Schema (`0001_init.sql`):**
- `projects(id text PK, config jsonb NOT NULL, last_digest_at timestamptz, updated_at timestamptz NOT NULL DEFAULT now())`
- `issues`:
  - `id bigserial PK`, `project_id text NOT NULL REFERENCES projects ON DELETE CASCADE`
  - `fingerprint text NOT NULL`, `environment text NOT NULL`, `service text NOT NULL`, `title text NOT NULL`, `level smallint NOT NULL`
  - `status text NOT NULL CHECK (status IN ('open','resolved'))`
  - `first_seen timestamptz NOT NULL`, `last_seen timestamptz NOT NULL`
  - `count int NOT NULL DEFAULT 1`, `pending_count int NOT NULL DEFAULT 0`, `reopened_count int NOT NULL DEFAULT 0`
  - `last_event jsonb NOT NULL`
  - `UNIQUE (project_id, fingerprint)`
- `events`:
  - `id bigserial PK`, `project_id text NOT NULL REFERENCES projects ON DELETE CASCADE`, `issue_id bigint REFERENCES issues ON DELETE SET NULL`
  - `source text NOT NULL`, `source_id text`, `environment text NOT NULL`, `service text NOT NULL`
  - `ts timestamptz NOT NULL`, `level smallint NOT NULL`, `message text NOT NULL`
  - `exception jsonb`, `context jsonb NOT NULL DEFAULT '{}'`, `raw text NOT NULL`
  - `meta jsonb NOT NULL DEFAULT '{}'`: instance, region, logger, file, line, function, hint, platform_kind
  - `UNIQUE (project_id, source, source_id)`, `INDEX (project_id, ts)`
- `alerts_outbox`:
  - `id bigserial PK`, `project_id text NOT NULL REFERENCES projects ON DELETE CASCADE`
  - `channel text NOT NULL`, `kind text NOT NULL CHECK (kind IN ('new','reopened','digest','down','recovered','cap_reached'))`
  - `payload jsonb NOT NULL`
  - `status text NOT NULL DEFAULT 'pending' CHECK (status IN ('pending','sent','failed','dropped'))`
  - `attempts int NOT NULL DEFAULT 0`, `next_attempt_at timestamptz NOT NULL DEFAULT now()`
  - `created_at timestamptz NOT NULL DEFAULT now()`, `sent_at timestamptz`, `error text`
  - `INDEX (status, next_attempt_at)`
- `health_state`:
  - `project_id text REFERENCES projects ON DELETE CASCADE`, `url text`, `environment text NOT NULL`
  - `consecutive_failures int NOT NULL DEFAULT 0`, `is_down bool NOT NULL DEFAULT false`
  - `first_failure_at timestamptz`, `last_checked_at timestamptz`
  - `PRIMARY KEY (project_id, url)`
- `source_cursors(project_id text REFERENCES projects ON DELETE CASCADE, source text, key text, cursor text NOT NULL, updated_at timestamptz NOT NULL DEFAULT now(), PRIMARY KEY (project_id, source, key))`

**Interfaces** (mọi hàm repo đều `async`, nhận `conn: psycopg.AsyncConnection` làm tham số đầu tiên):
- `storage/db.py`:
  - `load_queries(path: Path) -> Mapping[str, str]`: chép logic từ `ai-trip-planner/src/db/queries.py`.
  - `QUERIES_DIR`.
  - `async def apply_migrations(conn, migrations_dir: Path) -> list[str]`: bản async của `ai-trip-planner/scripts/migrate.py`, dùng advisory lock `LOCK_ID = 7_420_101`.
  - `async def open_pool(database_url: str) -> AsyncConnectionPool`.
- `projects.upsert_projects(conn, projects: Mapping[str, ProjectConfig]) -> None`
- `projects.get_last_digest_at(conn, project_id) -> datetime | None`, `projects.set_last_digest_at(conn, project_id, at) -> None`
- `events.insert_event(conn, event: LogEvent, issue_id: int | None) -> int | None`: trả về `None` khi trùng `(project_id, source, source_id)`, dùng `ON CONFLICT DO NOTHING RETURNING id`.
- `issues.get_issue(conn, project_id, fingerprint) -> IssueRow | None`. `IssueRow` là dataclass frozen gồm `id, status, count, pending_count, last_seen, title, service`.
- `issues.create_issue(conn, project_id, fingerprint, event: LogEvent, title: str) -> int`
- `issues.record_repeat(conn, project_id, issue_id, event, *, reopen: bool) -> None`: `count+1`, `last_seen`, `last_event`. Nếu `reopen=True` thì `status='open'` và `reopened_count+1`, ngược lại `pending_count+1`.
- `issues.take_pending(conn, project_id) -> list[IssueRow]`: trả các issue có `pending_count > 0` và reset về 0 trong cùng một câu lệnh (`UPDATE … RETURNING` với giá trị cũ).
- `issues.resolve_stale(conn, project_id, before: datetime) -> int`
- `events.delete_older_than(conn, project_id, before) -> int`, `issues.delete_resolved_older_than(conn, project_id, before) -> int`
- `outbox.enqueue(conn, alert: Alert, channels: Sequence[str], now: datetime) -> None`: mỗi channel một dòng, `created_at = next_attempt_at = now`. Mọi lời gọi `enqueue` ở các task sau đều truyền `now`.
- `outbox.claim_due(conn, now, limit: int = 20) -> list[OutboxRow]`: `FOR UPDATE SKIP LOCKED`, dùng trong transaction. `OutboxRow` là dataclass frozen gồm `id, project_id, channel, kind, payload, attempts`.
- `outbox.mark_sent(conn, id, now)`, `outbox.mark_retry(conn, id, next_attempt_at, error)`, `outbox.mark_failed(conn, id, error)`, `outbox.mark_dropped(conn, id, reason)`
- `outbox.sent_count_since(conn, project_id: str | None, channel, since) -> int`: `project_id=None` nghĩa là đếm toàn cục. Không đếm `kind='cap_reached'`.
- `outbox.cap_notice_sent_since(conn, project_id, channel, since) -> bool`
- `outbox.delete_finished_older_than(conn, before) -> int`: toàn cục.
- `health_state.lock(conn, project_id, url, environment) -> HealthRow`, `health_state.save(conn, row: HealthRow) -> None`
- `cursors.get_cursor(conn, project_id, source, key) -> str | None`, `cursors.set_cursor(conn, project_id, source, key, cursor) -> None`
- `scripts/migrate.py`: đọc `load_settings().database_url` và chạy `apply_migrations`.

- [ ] **Step 1:** `tests/integration/conftest.py`: giống conftest của trip-planner nhưng dùng async. Database test là `<dbname>_test`, lấy từ `DATABASE_URL`. Mỗi session drop rồi tạo lại `public`, apply migrations. Fixture `conn` truncate mọi bảng trừ `schema_migrations`. Gắn marker `integration` cho mọi test trong thư mục. Các fixture dùng chung cho các task sau: `pool` (một `AsyncConnectionPool` tới DB test), `projects` (dict `ProjectConfig` gồm `p1` và `p2`, notify `gmail` qua `to_env="R_P1"`/`"R_P2"`), `project` (upsert `p1` vào bảng `projects`), `project2` (upsert `p2`).
- [ ] **Step 2: Viết test fail**

```python
async def test_migrations_are_idempotent(conn):
    assert await apply_migrations(conn, MIGRATIONS) == []

async def test_insert_event_dedupes_source_id(conn, project):
    e = make_event(source="fly", source_id="abc")
    assert await events.insert_event(conn, e, None) is not None
    assert await events.insert_event(conn, e, None) is None

async def test_take_pending_resets(conn, project):
    iid = await issues.create_issue(conn, "p1", "fp", make_event(), "t")
    await issues.record_repeat(conn, "p1", iid, make_event(), reopen=False)
    assert [r.pending_count for r in await issues.take_pending(conn, "p1")] == [1]
    assert await issues.take_pending(conn, "p1") == []

async def test_issue_is_scoped_by_project(conn, project, project2):
    await issues.create_issue(conn, "p1", "fp", make_event(), "t")
    assert await issues.get_issue(conn, "p2", "fp") is None

async def test_claim_due_skips_future_and_locked(conn, project): ...
    # 1 dòng đến hạn + 1 dòng next_attempt_at ở tương lai -> claim_due trả đúng 1 dòng

async def test_sent_count_excludes_cap_notice(conn, project): ...

async def test_kind_check_constraint(conn, project):
    with pytest.raises(psycopg.errors.CheckViolation):
        await conn.execute("INSERT INTO alerts_outbox (project_id, channel, kind, payload) "
                           "VALUES ('p1','gmail','bogus','{}')")
```

- [ ] **Step 3:** Chạy `docker compose up -d db && RUN pytest tests/integration/test_repositories.py -v`. Kết quả mong đợi: FAIL.
- [ ] **Step 4:** Viết migration, các file `.sql`, `db.py`, repositories và `scripts/migrate.py`.
- [ ] **Step 5:** Chạy lại lệnh ở Step 3. Kết quả mong đợi: PASS. `RUN python scripts/migrate.py` in ra `1 migration(s) applied` ở lần đầu, `0` ở lần sau.

### Task 6: Pipeline và chính sách cảnh báo

**Files:**
- Create: `src/aiops/core/policy.py`, `src/aiops/processing.py`
- Test: `tests/unit/core/test_policy.py`, `tests/integration/test_processing.py`

**Interfaces:**
- `core/policy.py`:
  - `class Decision(StrEnum)`: `NEW, REOPENED, REPEAT`.
  - `decide(existing_status: Literal["open","resolved"] | None) -> Decision`: `None` cho `NEW`, `"resolved"` cho `REOPENED`, `"open"` cho `REPEAT`.
  - `class CapVerdict(StrEnum)`: `SEND, SEND_CAP_NOTICE, DROP`.
  - `cap_verdict(kind: AlertKind, project_sent: int, project_cap: int, notice_sent: bool, global_sent: int, global_cap: int) -> CapVerdict`. Quy tắc:
    - `kind == CAP_REACHED` → `SEND` trừ khi `global_sent >= global_cap`, khi đó `DROP`.
    - `kind == DIGEST` và `global_sent >= global_cap * 0.9` → `DROP` (digest bị bỏ trước).
    - `global_sent >= global_cap` → `DROP`.
    - `project_sent >= project_cap` → `SEND_CAP_NOTICE` nếu `not notice_sent`, ngược lại `DROP`.
    - còn lại → `SEND`.
  - `utc_day_start(now: datetime) -> datetime`.
- `processing.py`:
  - `@dataclass(frozen=True) class IngestResult`: `stored: int`, `duplicates: int`, `alerts: int`.
  - `async def ingest_events(conn, events: Sequence[LogEvent], projects: Mapping[str, ProjectConfig], now: datetime) -> IngestResult`. `now` dùng cho `enqueue`. Với mỗi event, theo thứ tự:
    1. Bỏ qua nếu project không có trong `projects` hoặc `not should_store`.
    2. Nếu `should_alert`:
       - Tính `fp`, lấy issue, `decide`.
       - `NEW`: `create_issue` và enqueue `Alert(kind=NEW)`.
       - `REOPENED`: `record_repeat(reopen=True)` và enqueue `REOPENED`.
       - `REPEAT`: `record_repeat(reopen=False)`, không enqueue.
    3. `insert_event(issue_id)`. Nếu trả về `None` (trùng) thì **rollback mọi thay đổi của event này** (savepoint mỗi event) và tăng `duplicates`.
    4. Kênh enqueue là `[n.channel for n in project.notify]`.
    - Payload của `NEW` và `REOPENED` gồm: `project_id, environment, service, level (tên), title, message, exception (type, message, stacktrace đã cắt còn 50 dòng), context, instance, region, first_seen, last_seen, count, hint, issue_id`.

- [ ] **Step 1: Viết test fail (unit, policy)**

```python
@pytest.mark.parametrize("status,expected", [(None, Decision.NEW), ("resolved", Decision.REOPENED),
                                             ("open", Decision.REPEAT)])
def test_decide(status, expected): assert decide(status) is expected

def test_cap_project_reached_sends_one_notice():
    assert cap_verdict(AlertKind.NEW, 100, 100, False, 100, 400) is CapVerdict.SEND_CAP_NOTICE
    assert cap_verdict(AlertKind.NEW, 100, 100, True, 101, 400) is CapVerdict.DROP

def test_cap_global_drops_digest_first():
    assert cap_verdict(AlertKind.DIGEST, 0, 100, False, 360, 400) is CapVerdict.DROP
    assert cap_verdict(AlertKind.NEW, 0, 100, False, 360, 400) is CapVerdict.SEND
    assert cap_verdict(AlertKind.DOWN, 0, 100, False, 400, 400) is CapVerdict.DROP
```

- [ ] **Step 2: Viết test fail (integration, processing)**

```python
async def test_burst_of_identical_errors_enqueues_one_alert(conn, project, projects):
    evs = [make_event(source_id=str(i)) for i in range(50)]
    r = await ingest_events(conn, evs, projects, T0)
    assert (r.stored, r.alerts) == (50, 1)
    assert (await issues.get_issue(conn, "p1", fingerprint(evs[0]))).pending_count == 49

async def test_duplicate_source_id_is_ignored(conn, project, projects):
    e = make_event(source_id="x")
    await ingest_events(conn, [e], projects, T0)
    r = await ingest_events(conn, [e], projects, T0)
    assert (r.stored, r.duplicates, r.alerts) == (0, 1, 0)
    assert (await issues.get_issue(conn, "p1", fingerprint(e))).count == 1

async def test_resolved_issue_reopens(conn, project, projects): ...
    # resolve_stale rồi cùng lỗi xuất hiện lại -> enqueue REOPENED, status 'open'

async def test_warning_stored_without_issue_or_alert(conn, project, projects): ...
async def test_unknown_project_is_skipped(conn, project, projects): ...
```

- [ ] **Step 3:** Chạy `RUN pytest tests/unit/core/test_policy.py tests/integration/test_processing.py -v`. Kết quả mong đợi: FAIL.
- [ ] **Step 4:** Viết `policy.py` và `processing.py`. Mỗi event chạy trong một `async with conn.transaction()`, đóng vai trò savepoint.
- [ ] **Step 5:** Chạy lại lệnh ở Step 3. Kết quả mong đợi: PASS.

### Task 7: Nguồn Fly: client, parser, puller

> **Cập nhật sau spike (Task 1, xem `docs/sources/fly.md`). Các điểm dưới đây ghi đè Interfaces bên dưới nếu mâu thuẫn:**
> 1. Header `Authorization` là **nguyên giá trị token** (đã có sẵn tiền tố `FlyV1 `), không thêm `Bearer`. Dùng chung cho Machines API.
> 2. `next_token == ""` (không có dòng mới) thì **giữ cursor cũ**. Trang có đủ 100 dòng thì gọi tiếp ngay trong cùng một chu kỳ, tối đa 10 trang.
> 3. Không có process group trong log: **bắt buộc** dùng `FlyMachinesClient` (`config.metadata.fly_process_group` theo machine id = `instance`). Machine id lạ thì refresh cache một lần, vẫn không có thì `unknown`.
> 4. `level` của dòng `app` luôn là `info`: với dòng `app` không phải JSON thì **bỏ qua `line.level`**, dò từ khoá trong message (đã bỏ mã ANSI).
> 5. Dòng exit/OOM đến với provider **`app`** (từ init của Fly, có mã ANSI). Regex nền tảng chạy trên **mọi dòng không phải JSON**, bất kể provider, dùng `re.search` sau khi bỏ ANSI.
>    - `Main child exited normally with code: N`: N khác 0 → `CRITICAL`, `platform_kind="exit"`; N bằng 0 → `INFO`. `PLANNED_EXIT_CODES` giữ `{0, 130, 143}`.
>    - OOM (`Out of memory: Killed process`, `Process appears to have been OOM killed`) → `CRITICAL`, `"oom"`.
>    - `machine has reached its max restart count` → `CRITICAL`, `"restart_limit"`.
>    - `machine exited with exit code N, not restarting` với N khác 0 → `CRITICAL`, `"exit"`.
> 6. **Health check của Fly (`has failed`) chỉ được lưu ở mức `WARNING`, không cảnh báo.** Lý do: nó bắn mỗi lần boot rồi pass sau khoảng 5 giây, nên CRITICAL sẽ gây báo động giả mỗi lần deploy hoặc autostart. App sập thật thì health probe của ai-ops báo (3 lần hỏng liên tiếp). Đây là quyết định của người lập kế hoạch, lệch so với spec 5.4.
> 7. `FlyPushParser`: event NATS không có id, nên `source_id = sha1(timestamp|instance|message)`.
> 8. Timestamp có tối đa 9 chữ số thập phân: parse bằng cách cắt còn 6 chữ số.
> 9. Test dùng các fixture thật: `logs_page_app.json`, `logs_page_platform.json`, `nats_event_sample.json`.

**Files:**
- Create: `src/aiops/sources/__init__.py`, `src/aiops/sources/registry.py`, `src/aiops/sources/fly/{__init__,client,parser,puller}.py`
- Test: `tests/unit/sources/test_fly_parser.py`, `tests/unit/sources/test_fly_puller.py`

**Interfaces** (tên trường JSON lấy theo `docs/sources/fly.md` từ Task 1):
- `client.py`:
  - `@dataclass(frozen=True) FlyLogLine`: `id: str`, `timestamp: datetime`, `message: str`, `level: str | None`, `instance: str | None`, `region: str | None`, `provider: str | None`, `process_group: str | None`.
  - `@dataclass(frozen=True) FlyLogPage`: `lines: list[FlyLogLine]`, `next_token: str`.
  - `class FlyLogsClient`: `__init__(self, http: httpx.AsyncClient, base_url: str, token: str)`, `async def fetch(self, app: str, next_token: str | None) -> FlyLogPage`. Khi HTTP status khác 2xx thì raise `httpx.HTTPStatusError`.
  - `class FlyMachinesClient`: `async def process_groups(self, app: str) -> dict[str, str]`. Chỉ cần nếu Task 1 kết luận log không có process group. Cache 10 phút.
- `parser.py`:
  - `MAX_RAW = 16_384`.
  - `PLANNED_EXIT_CODES = frozenset({0, 130, 143})`.
  - `parse_fly_line(line: FlyLogLine, *, project_id: str, environment: str, app: str) -> LogEvent`:
    - `service = f"{app}/{line.process_group or 'unknown'}"`, `source="fly"`, `source_id=line.id`, `hint=f"fly logs -a {app} -i {line.instance}"`.
    - Nếu `line.provider == "app"` và message là object JSON thì map:
      - `ts`, `level`, `logger`, `file`, `line`, `func` vào các trường cùng nghĩa (`func` thành `function`).
      - `msg` thành `message`.
      - `exc` thành `parse_python_traceback(exc)` (nếu parse không ra thì dùng `ExceptionInfo(type="Exception", message=msg, stacktrace=exc)`).
      - `ctx` (dict) thành `context` (ép giá trị thành `str`).
    - Ngược lại là text: `level = Level.parse(line.level)`. Nếu không có thì dò từ khoá `ERROR|CRITICAL|FATAL|WARNING|WARN` đầu tiên trong message. Mặc định `INFO`.
    - Dòng của nền tảng (`provider != "app"`) được nhận dạng bằng các regex lấy từ chuỗi thật trong Task 1:
      - OOM → `CRITICAL`, `platform_kind="oom"`.
      - exit với code nằm ngoài `PLANNED_EXIT_CODES` → `CRITICAL`, `platform_kind="exit"`. `# ponytail: mã thoát là heuristic cho "dừng có kế hoạch"; nếu deploy làm sinh mã khác, thêm vào PLANNED_EXIT_CODES.`
      - exit với code nằm trong `PLANNED_EXIT_CODES` → `INFO`.
      - hết số lần restart → `CRITICAL`, `platform_kind="restart_limit"`.
      - health check thất bại → `CRITICAL`, `platform_kind="health_check"`.
    - `raw` cắt còn `MAX_RAW`. JSON hỏng thì xử lý như text, không raise.
  - `class FlyPushParser` (`name = "fly"`): `__init__(self, projects: Mapping[str, ProjectConfig])`. `parse(payload)` nhận list event của Vector (format NATS), dùng `route_app` để ra project, rồi gọi `parse_fly_line`. Khung của push, test bằng một fixture tự viết theo format NATS ghi trong `docs/sources/fly.md`.
- `puller.py`:
  - `class FlyPuller` (thoả `PullSource`, `name="fly {project_id}/{app}"`): `__init__(self, client: FlyLogsClient, pool: AsyncConnectionPool, project_id: str, environment: str, app: str, interval_s: float)`.
  - `async def poll(self) -> list[LogEvent]`:
    1. Đọc cursor `(project_id, "fly", app)`.
    2. Gọi `fetch`.
    3. Không có cursor (lần chạy đầu): lưu `next_token` và **bỏ các dòng**, trả `[]`.
    4. Có cursor: parse các dòng, giữ cursor mới để `commit()` lưu sau khi worker ingest xong, trả events.
    5. Lỗi HTTP hoặc timeout: **không đổi cursor**, raise lại để vòng lặp worker backoff.
- `registry.py`:
  - `build_pull_sources(projects, settings, pool, http) -> list[PullSource]`: mỗi `(project, environment, fly source, app)` tạo một `FlyPuller`. Nếu có nguồn fly mà thiếu `FLY_API_TOKEN` thì raise `ConfigError`.
  - `build_push_parsers(projects) -> Mapping[str, PushParser]`: trả `{"fly": FlyPushParser(projects)}`.

- [ ] **Step 1: Viết test fail (parser)**, dùng fixture từ Task 1

```python
def test_parse_trip_planner_json_line():
    line = fly_line(provider="app", process_group="worker", message=json.dumps({
        "ts": "2026-11-30T10:00:00Z", "level": "ERROR", "logger": "planning.plan_generator",
        "file": "src/planning/plan_generator.py", "line": 88, "func": "generate",
        "msg": "plan failed", "exc": TB, "ctx": {"job_id": "42"}}))
    e = parse_fly_line(line, project_id="ai-trip-planner", environment="production", app="ai-trip-api")
    assert e.service == "ai-trip-api/worker" and e.level is Level.ERROR
    assert e.exception.function == "route" and e.context == {"job_id": "42"}
    assert e.hint.startswith("fly logs -a ai-trip-api -i ")

def test_parse_malformed_and_huge_lines():
    e1 = parse_fly_line(fly_line(provider="app", message='{"level": "ERROR", '), **KW)
    assert e1.level is Level.ERROR and e1.exception is None
    e2 = parse_fly_line(fly_line(provider="app", message="x" * 70_000), **KW)
    assert len(e2.raw) == 16_384

def test_planned_stops_are_info():
    for code in (0, 130, 143):
        e = parse_fly_line(fly_line(provider="runner", message=exit_message(code)), **KW)
        assert e.level is Level.INFO and e.platform_kind is None

def test_crash_exit_and_oom_are_critical():
    assert parse_fly_line(fly_line(provider="runner", message=exit_message(1)), **KW).platform_kind == "exit"
    assert parse_fly_line(fly_line(provider="runner", message=OOM_MESSAGE), **KW).level is Level.CRITICAL

def test_fixture_pages_parse_without_error():
    for name in ("logs_page_app.json", "logs_page_platform.json"):
        page = page_from_fixture(name)   # dùng cùng hàm decode với FlyLogsClient.fetch
        assert all(parse_fly_line(l, **KW) for l in page.lines)
```

`exit_message(code)` và `OOM_MESSAGE` lấy đúng chuỗi đã ghi trong `docs/sources/fly.md`.

- [ ] **Step 2: Viết test fail (puller)**, dùng `httpx.MockTransport` và DB integration (đặt trong `tests/integration/test_fly_puller.py` vì cần cursor)

```python
async def test_first_poll_skips_backlog_and_saves_cursor(pool, project): ...
    # transport trả 3 dòng + next_token "t1" -> poll() == [], cursor == "t1"

async def test_next_poll_returns_lines_and_advances(pool, project): ...
    # cursor "t1" -> request có next_token=t1 -> trả 2 events, cursor == "t2"

async def test_puller_keeps_cursor_on_http_error(pool, project):
    # cursor "t1", transport trả 429 -> pytest.raises(httpx.HTTPStatusError); cursor vẫn "t1"
    ...

def test_build_pull_sources_requires_token(): ...   # settings không có fly_api_token -> ConfigError
```

- [ ] **Step 3:** Chạy `RUN pytest tests/unit/sources tests/integration/test_fly_puller.py -v`. Kết quả mong đợi: FAIL.
- [ ] **Step 4:** Viết `client.py`, `parser.py`, `puller.py`, `registry.py`.
- [ ] **Step 5:** Chạy lại lệnh ở Step 3. Kết quả mong đợi: PASS.

### Task 8: Health probe

**Files:**
- Create: `src/aiops/sources/health/{__init__,probe}.py`
- Test: `tests/integration/test_health_probe.py`

**Interfaces:**
- `storage.repositories.health_state.HealthRow` (dataclass frozen): `project_id, url, environment, consecutive_failures, is_down, first_failure_at, last_checked_at`.
- `class HealthProbe`: `__init__(self, http: httpx.AsyncClient, pool, project: ProjectConfig, environment: str, check: HealthCheckConfig)`, `interval_s = check.interval_s`, `async def run_once(self, now: datetime) -> AlertKind | None`.
  - Request thành công khi status là 2xx trong `timeout_s`. Lỗi kết nối hoặc timeout tính là thất bại.
  - Thất bại thì `consecutive_failures + 1`, ghi `first_failure_at` ở lần hỏng đầu. Khi số lần chạm `failures_before_alert` và `not is_down` thì đặt `is_down`, enqueue `Alert(DOWN, payload={project_id, environment, url, since: first_failure_at, failures, last_error})` và trả về `DOWN`.
  - Thành công khi `is_down` thì enqueue `RECOVERED` với `payload={…, downtime_s}`, reset trạng thái, trả về `RECOVERED`.
  - Các trường hợp khác trả về `None`.

- [ ] **Step 1: Viết test fail**

```python
async def test_down_after_three_failures_then_recovered(pool, project, projects):
    probe = make_probe(responses=[503, 503, 503, 503, 200])
    kinds = [await probe.run_once(T0 + timedelta(minutes=i)) for i in range(5)]
    assert kinds == [None, None, AlertKind.DOWN, None, AlertKind.RECOVERED]
    rec = await last_outbox_payload(pool, "recovered")
    assert rec["downtime_s"] == 240

async def test_timeout_counts_as_failure(pool, project, projects): ...  # transport raise httpx.ReadTimeout
async def test_single_blip_no_alert(pool, project, projects): ...       # [503, 200, 503, 200] -> toàn None
```

- [ ] **Step 2:** Chạy `RUN pytest tests/integration/test_health_probe.py -v`. Kết quả mong đợi: FAIL.
- [ ] **Step 3:** Viết `probe.py`.
- [ ] **Step 4:** Chạy lại lệnh ở Step 2. Kết quả mong đợi: PASS.

### Task 9: Gmail notifier và dispatcher

**Files:**
- Create: `src/aiops/notifiers/{__init__,registry}.py`, `src/aiops/notifiers/gmail/{__init__,notifier,render}.py`, `src/aiops/notifiers/gmail/templates/{alert.html.j2,alert.txt.j2}`, `src/aiops/dispatch.py`
- Test: `tests/unit/notifiers/test_gmail_render.py`, `tests/unit/notifiers/test_gmail_notifier.py`, `tests/integration/test_dispatch.py`

**Interfaces:**
- `render.py`: `render_email(alert: Alert, tz: ZoneInfo) -> RenderedEmail`, trong đó `RenderedEmail` là dataclass frozen gồm `subject, text, html`. Template Jinja2 dùng `autoescape=True` cho html. Định dạng subject:
  - `NEW`: `[ai-ops][{project}][{environment}][{service}][{LEVEL}] {title}`
  - `REOPENED`: như `NEW`, thêm `[REOPENED]` trước title
  - `DOWN`: `[ai-ops][{project}][{environment}][DOWN] {url}`
  - `RECOVERED`: `[ai-ops][{project}][{environment}][RECOVERED] {url} (down {downtime})`
  - `DIGEST`: `[ai-ops][{project}][DIGEST] {n} issue có lần lặp mới`
  - `CAP_REACHED`: `[ai-ops][{project}][CAP] Đã chạm trần {cap} email/ngày, tạm dừng đến 00:00 UTC`
  
  Thân email theo spec 5.5. Thời gian hiển thị theo `tz`, dạng `YYYY-MM-DD HH:MM:SS (GMT+7)`.
- `notifier.py`: `class GmailNotifier` (`channel = "gmail"`): `__init__(self, user: str, app_password: str, send: SendFn = aiosmtplib.send, tz: ZoneInfo)`. `send(alert, recipients)` dựng `EmailMessage` multipart (text + html), `From=user`, `To=", ".join(recipients)`, rồi gọi `send(msg, hostname="smtp.gmail.com", port=587, start_tls=True, username=user, password=app_password, timeout=30)`. Mọi `aiosmtplib.SMTPException` hoặc `OSError` được bọc thành `NotifyError`.
- `registry.py`: `build_notifiers(settings) -> dict[str, Notifier]`. Có `gmail_user` và `gmail_app_password` thì trả `{"gmail": GmailNotifier(...)}`. Hàm `known_channels() -> set[str]` trả `{"gmail"}`, được `load_projects` dùng để validate.
- `dispatch.py`:
  - `MAX_ATTEMPTS = 10` (backoff chạm trần 30 phút, tổng khoảng 2,5 giờ).
  - `backoff(attempts: int) -> timedelta`: `min(30s * 2**attempts, 30 phút)`.
  - `async def dispatch_due(pool, notifiers: Mapping[str, Notifier], projects, env: Mapping[str, str], settings, now) -> int`. Trong một transaction:
    1. `claim_due`.
    2. Với mỗi dòng: tính `cap_verdict`, dùng `sent_count_since(project, channel, utc_day_start(now))`, đếm toàn cục và `cap_notice_sent_since`.
    3. `DROP` → `mark_dropped`.
    4. `SEND_CAP_NOTICE` → `mark_dropped`, rồi `enqueue(Alert(CAP_REACHED, {project_id, cap}), [channel])`. Nó sẽ được gửi ở lần dispatch kế tiếp. `cap_notice_sent_since` đếm cả cap notice đang `pending` lẫn đã `sent`, nên chỉ có một notice mỗi ngày.
    5. `SEND` → `alert = Alert(..., payload=redact_payload(row.payload))`, rồi `notifier.send(alert, recipients(...))`, rồi `mark_sent`.
    6. `NotifyError` → `attempts+1 >= MAX_ATTEMPTS` thì `mark_failed` và `logger.error`. Ngược lại `mark_retry(now + backoff(attempts))`.
    7. Lỗi của một dòng không làm dừng các dòng khác.
  
  Trả về số dòng đã gửi.

- [ ] **Step 1: Viết test fail**

```python
def test_subject_new_and_reopened():
    e = render_email(new_alert(title="OpenRouterError: 429 (orchestrator.py:route)"), VN)
    assert e.subject == ("[ai-ops][ai-trip-planner][production][ai-trip-api/worker][ERROR] "
                         "OpenRouterError: 429 (orchestrator.py:route)")
    assert "[REOPENED]" in render_email(new_alert(kind=AlertKind.REOPENED), VN).subject

def test_body_contains_hint_and_vn_time():
    e = render_email(new_alert(first_seen="2026-11-30T03:00:00+00:00"), VN)
    assert "fly logs -a ai-trip-api" in e.text and "2026-11-30 10:00:00" in e.text

def test_html_escapes_message():
    assert "<script>" not in render_email(new_alert(message="<script>x</script>"), VN).html

async def test_gmail_notifier_builds_message():
    sent = []
    async def fake_send(msg, **kw): sent.append((msg, kw))
    await GmailNotifier("me@gmail.com", "pw", send=fake_send, tz=VN).send(new_alert(), ["a@x.com"])
    msg, kw = sent[0]
    assert msg["To"] == "a@x.com" and kw["hostname"] == "smtp.gmail.com" and kw["port"] == 587
    assert kw["start_tls"] is True

async def test_gmail_wraps_smtp_errors():
    async def boom(msg, **kw): raise aiosmtplib.SMTPAuthenticationError(535, "bad")
    with pytest.raises(NotifyError):
        await GmailNotifier("me", "pw", send=boom, tz=VN).send(new_alert(), ["a@x.com"])
```

```python
# tests/integration/test_dispatch.py, FakeNotifier ghi lại các alert, có thể cấu hình để raise NotifyError
async def test_dispatch_sends_redacted(pool, project, projects): ...
    # payload message "token=abc" -> fake nhận "token=***", dòng outbox 'sent'

async def test_send_failure_backs_off_then_fails(pool, project, projects):
    # fake luôn raise; gọi dispatch_due MAX_ATTEMPTS lần, mỗi lần now += 1 giờ
    # -> attempts tăng dần, next_attempt_at = now + backoff, lần cuối status 'failed'
    # một dự án khác có fake chạy được vẫn được 'sent' trong cùng lần gọi
    ...

async def test_project_cap_sends_one_notice_then_drops(pool, project, projects): ...
    # policy.daily_cap = 2, enqueue 4 alert NEW, gọi dispatch_due 2 lần
    # -> 2 NEW sent, 2 NEW dropped, đúng 1 CAP_REACHED sent
```

- [ ] **Step 2:** Chạy `RUN pytest tests/unit/notifiers tests/integration/test_dispatch.py -v`. Kết quả mong đợi: FAIL.
- [ ] **Step 3:** Viết render, templates, notifier, registry và dispatch.
- [ ] **Step 4:** Chạy lại lệnh ở Step 2. Kết quả mong đợi: PASS.

### Task 10: Bảo trì (digest, resolver, retention) và worker

**Files:**
- Create: `src/aiops/maintenance.py`, `src/aiops/workers/{__init__,main}.py`
- Test: `tests/integration/test_maintenance.py`, `tests/unit/test_worker_loop.py`

**Interfaces:**
- `maintenance.py`:
  - `async def run_digests(conn, projects, now) -> int`: với mỗi dự án đã đủ `digest_interval_min` kể từ `last_digest_at` (hoặc chưa có), gọi `take_pending`. Nếu có issue thì enqueue `Alert(DIGEST, {project_id, issues: [{title, service, new_count, total_count, last_seen}]})` và `set_last_digest_at(now)`. Trả về số digest đã tạo.
  - `async def resolve_stale(conn, projects, now) -> int`: với mỗi dự án, `before = now - resolve_after_h`.
  - `async def apply_retention(conn, projects, now) -> int`: `events` và `issues` đã resolved theo `retention_days` của từng dự án. Outbox đã kết thúc quá 7 ngày thì xoá (toàn cục).
- `workers/main.py`:
  - `async def run_every(name: str, interval_s: float, fn: Callable[[], Awaitable[object]], stop: asyncio.Event, max_backoff_s: float = 60) -> None`: gọi `fn` mỗi `interval_s`. Exception thì `logger.exception` và chờ `min(interval * 2**n, max_backoff_s)`, thành công thì reset. Không bao giờ để exception lọt ra ngoài.
  - `async def main() -> None`:
    1. `load_settings`, `logging.basicConfig(level, format="%(asctime)s %(levelname)s %(name)s %(message)s")`.
    2. `load_projects(settings.projects_dir, os.environ, known_channels())`.
    3. `open_pool`, `apply_migrations`, `upsert_projects`.
    4. `build_notifiers`. Nếu một dự án dùng channel chưa được cấu hình (ví dụ thiếu `GMAIL_*`) thì raise `ConfigError`.
    5. `build_pull_sources` và các `HealthProbe`.
    6. Chạy trong `asyncio.TaskGroup`:
       - mỗi pull source: `poll` rồi `ingest_events`, chu kỳ `interval_s`
       - mỗi probe: chu kỳ `interval_s`
       - `dispatch_due` mỗi 5 giây
       - `run_digests` mỗi 60 giây
       - `resolve_stale` mỗi 300 giây
       - `apply_retention` mỗi 3600 giây
    7. SIGINT/SIGTERM thì set `stop`.
  
  Chạy bằng lệnh `python -m aiops.workers.main`.

- [ ] **Step 1: Viết test fail**

```python
async def test_digest_lists_pending_and_respects_interval(conn, project, projects):
    # 1 issue có pending_count 3 -> run_digests(now) == 1, payload issues[0]["new_count"] == 3
    # gọi lại lúc now + 10 phút với pending mới -> 0 (chưa đủ 30 phút)
    ...

async def test_resolve_after_24h(conn, project, projects): ...
async def test_retention_is_per_project(conn, project, project2, projects): ...
    # p1 retention 1 ngày, p2 30 ngày, event 2 ngày tuổi -> chỉ event của p1 bị xoá

async def test_run_every_survives_exceptions():
    calls = 0
    async def flaky():
        nonlocal calls; calls += 1
        if calls == 1: raise RuntimeError("x")
        if calls == 3: stop.set()
    stop = asyncio.Event()
    await asyncio.wait_for(run_every("t", 0.01, flaky, stop, max_backoff_s=0.02), 2)
    assert calls == 3
```

- [ ] **Step 2:** Chạy `RUN pytest tests/integration/test_maintenance.py tests/unit/test_worker_loop.py -v`. Kết quả mong đợi: FAIL.
- [ ] **Step 3:** Viết `maintenance.py` và `workers/main.py`.
- [ ] **Step 4:** Chạy lại lệnh ở Step 2. Kết quả mong đợi: PASS.

### Task 11: API (health, ready, ingest)

**Files:**
- Create: `src/aiops/api/{__init__,main,envelope}.py`, `src/aiops/api/routes/{__init__,health,ingest}.py`
- Test: `tests/integration/test_api.py`

**Interfaces:**
- `envelope.py`: `class ApiResponse[T](BaseModel)` gồm `success: bool`, `data: T | None = None`, `error: str | None = None`. Một exception handler render `HTTPException` và `RequestValidationError` về đúng shape này, status code khớp.
- `main.py`: `app_factory() -> FastAPI`. Lifespan mở pool, nạp projects, `build_push_parsers`, rồi gắn vào `app.state`. Router: health và ingest.
- `GET /health` → `200 {"success": true, "data": {"status": "ok"}}`
- `GET /ready` → `SELECT 1`. Thành công thì 200 `{"status": "ready"}`, lỗi thì 503 `error="database unavailable"`.
- `POST /ingest/{source}`:
  - Thiếu `Authorization: Bearer <t>` hoặc token sai → 401. So sánh bằng `hmac.compare_digest` với từng token trong `INGEST_TOKENS`. Danh sách rỗng thì luôn 401.
  - `source` không có trong push parsers → 404.
  - Body lớn hơn 5 MB → 413.
  - Parser raise `ValueError` → 422.
  - Thành công thì gọi `ingest_events` và trả 200 `data={"accepted": n, "stored": r.stored, "duplicates": r.duplicates}`.

- [ ] **Step 1: Viết test fail** (`httpx.AsyncClient(transport=ASGITransport(app))`, settings trỏ tới DB test, `INGEST_TOKENS=t1`)

```python
async def test_health(client): assert (await client.get("/health")).json()["data"] == {"status": "ok"}
async def test_ready(client): assert (await client.get("/ready")).status_code == 200
async def test_ingest_requires_token(client):
    r = await client.post("/ingest/fly", json=[])
    assert r.status_code == 401 and r.json()["success"] is False and r.json()["error"]
async def test_ingest_unknown_source(client): ...   # Bearer t1, /ingest/nope -> 404
async def test_ingest_bad_payload(client): ...      # json={"not": "a list"} -> 422
async def test_ingest_fly_sample_stores(client): ... # fixture NATS-format 1 dòng ERROR -> stored == 1
```

- [ ] **Step 2:** Chạy `RUN pytest tests/integration/test_api.py -v`. Kết quả mong đợi: FAIL.
- [ ] **Step 3:** Viết API.
- [ ] **Step 4:** Chạy lại lệnh ở Step 2. Kết quả mong đợi: PASS.

### Task 12: Docker, compose đầy đủ, send_sample, smoke test local

**Files:**
- Create: `Dockerfile`, `.dockerignore`, `scripts/send_sample.py`
- Modify: `docker-compose.yml` (thêm `api`, `worker`)

- [ ] **Step 1:** `Dockerfile`: theo mẫu Dockerfile của trip-planner (`python:3.12-slim`, `uv sync --frozen --no-dev --no-install-project`, `PYTHONPATH=/app/src`). Copy `src`, `sql`, `scripts`, `projects`. Không đặt `CMD` mặc định, compose sẽ chỉ định.
- [ ] **Step 2:** Compose:
  - `api`: `command: sh -c "python scripts/migrate.py && uvicorn aiops.api.main:app_factory --factory --host 0.0.0.0 --port 8000"`, `ports: ["127.0.0.1:8100:8000"]`.
  - `worker`: `command: sh -c "python scripts/migrate.py && python -m aiops.workers.main"`.
  - Cả hai dùng `env_file: .env`, `environment: DATABASE_URL: postgresql://${AIOPS_DB_USER}:${AIOPS_DB_PASSWORD}@db:5432/${AIOPS_DB_NAME}`, `depends_on: db: condition: service_healthy`, `restart: unless-stopped`.
- [ ] **Step 3:** `scripts/send_sample.py [--url http://localhost:8100] [--app ai-trip-api] [--level ERROR]`: POST một event format NATS của Fly vào `/ingest/fly`, token lấy dòng đầu tiên của `INGEST_TOKENS`. Event có `source_id` ngẫu nhiên, message dạng JSON giống log trip-planner, kèm một traceback giả. In response ra màn hình.
- [ ] **Step 4: Smoke test.** Chạy `docker compose up -d --build`, rồi `RUN python scripts/send_sample.py`. Kết quả mong đợi:
  - response `stored: 1`
  - trong 10 giây `docker compose logs worker` có dòng gửi thành công
  - hộp thư nhận email `[ai-ops][ai-trip-planner][production][ai-trip-api/worker][ERROR] …`
  
  Chạy `send_sample.py` thêm 3 lần nữa thì **không** có email mới. Sau 30 phút nhận đúng một email `DIGEST` với `new_count` 3.

### Task 13: ai-trip-planner xuất log JSON (repo `ai-trip-planner`)

**Files:**
- Modify: `ai-trip-planner/src/core/logger.py` (thêm `JsonFormatter`, sửa `setup_logging`)
- Modify: `ai-trip-planner/fly.toml` (`[env]` thêm `LOG_FORMAT = "json"`)
- Test: `ai-trip-planner/tests/unit/test_logger.py`

Chạy từ `ai-trip-planner` theo lệnh trong `CLAUDE.md` của repo đó (`UV_PROJECT_ENVIRONMENT=../.venv uv run pytest tests/unit/test_logger.py`). Chỉ lint các file đã sửa.

**Interfaces:**
- `class JsonFormatter(logging.Formatter)`: `__init__(self, root: str | None = None)`, `format(record) -> str`. Trả về một dòng `json.dumps(..., ensure_ascii=False)` gồm:
  - `ts` (ISO 8601 UTC, đến mili giây)
  - `level`, `logger`, `file` (đường dẫn tương đối theo `root`, cùng quy tắc với `ColorFormatter`), `line`, `func`
  - `msg` (`record.getMessage()`)
  - `exc` (chỉ có khi `exc_info`: `self.formatException`)
  - `ctx` (dict từ `_context`, chỉ có khi khác rỗng)
  
  Áp dụng `_COORDINATE` lên `msg` và `exc`.
- `setup_logging`: `config.ENV.get("LOG_FORMAT", "text").lower() == "json"` thì dùng `JsonFormatter`, ngược lại giữ `ColorFormatter`. Logic xoá handler cũ phải nhận ra cả hai loại formatter.

- [ ] **Step 1: Viết test fail**

```python
def test_json_formatter_one_line_with_context():
    rec = make_record("plan failed lat=21.0", exc=True)
    with log_context(job_id=42):
        line = JsonFormatter().format(rec)
    data = json.loads(line)
    assert "\n" not in line
    assert data["level"] == "ERROR" and data["func"] and data["ctx"] == {"job_id": "42"}
    assert "lat=*" in data["msg"] and data["exc"].startswith("Traceback")

def test_setup_logging_picks_json(monkeypatch):
    monkeypatch.setenv("LOG_FORMAT", "json")
    setup_logging()
    assert any(isinstance(h.formatter, JsonFormatter) for h in logging.getLogger().handlers)
    monkeypatch.setenv("LOG_FORMAT", "text")
    setup_logging()
    assert not any(isinstance(h.formatter, JsonFormatter) for h in logging.getLogger().handlers)
```

`make_record` có thể đã có trong `test_logger.py`, nếu có thì dùng lại.

- [ ] **Step 2:** Chạy test. Kết quả mong đợi: FAIL.
- [ ] **Step 3:** Viết `JsonFormatter`, sửa `setup_logging`, cập nhật docstring đầu module (phần ví dụ output) và `fly.toml`.
- [ ] **Step 4:** Chạy `UV_PROJECT_ENVIRONMENT=../.venv uv run pytest tests/unit/test_logger.py` và `uv run ruff check src/core/logger.py && uv run mypy src/core/logger.py`. Kết quả mong đợi: PASS.
- [ ] **Step 5:** Ghi chú cho chủ dự án: deploy lại trip-planner (`fly deploy`) để `LOG_FORMAT=json` có hiệu lực. Task 15 cần bước này.

### Task 14: README, tài liệu, khung mở rộng, CI

**Files:**
- Create: `README.md`, `docs/architecture.md`, `docs/adding-a-project.md`, `docs/adding-a-source.md`, `docs/adding-a-notifier.md`, `docs/notifiers/gmail.md`, `docs/runbook.md`
- Create: `src/aiops/analyzers/ai/README.md`, `collectors/fly/{Dockerfile,fly.toml,vector/ai-ops-sink.toml,README.md}`, `deploy/fly/fly.toml`, `.github/workflows/ci.yml`

Viết bằng tiếng Việt, cùng giọng với README của trip-planner. Mọi lệnh trong tài liệu phải là lệnh đã chạy được ở Task 12.

- [ ] **Step 1: `README.md`** có các mục theo thứ tự sau:
  1. ai-ops là gì (2–3 câu) và sơ đồ luồng dữ liệu (lấy từ spec 5.1).
  2. Tính năng hiện có và lộ trình (giai đoạn 2: AI, anomaly, LogStore, push collector, chạy trên Fly).
  3. Yêu cầu (Docker, uv, Python 3.12, tài khoản Gmail bật 2FA cùng App Password, token Fly chỉ đọc).
  4. Chạy nhanh local: `cp .env.example .env`, điền các biến, `docker compose up -d --build`, `send_sample.py`.
  5. Bảng cấu hình `.env`.
  6. Cấu hình dự án (`projects/*.yaml`, kèm ví dụ).
  7. Thêm dự án, thêm nguồn, thêm kênh (mỗi mục 3–5 dòng, link tới docs).
  8. Dev: chạy api/worker ngoài Docker, test, lint.
  9. Vận hành: link `docs/runbook.md`.
  10. **Rủi ro đã biết**: không ai theo dõi ai-ops; ai-ops chỉ chạy khi máy bật; API log của Fly không cam kết ổn định; worker của app treo mà không crash thì không phát hiện được. Mỗi rủi ro kèm cách tự kiểm tra (`docker compose ps`, `send_sample.py`).
  11. Cấu trúc thư mục (cây ở spec mục 7, đã chỉnh theo thực tế).
- [ ] **Step 2:** Các file docs:
  - `architecture.md`: các lớp, quy tắc không import vào `core/`, các port, các điểm mở rộng chưa có code (`LogStore`, `Analyzer`).
  - `adding-a-*.md`: các bước cụ thể, file nào cần tạo, đăng ký ở registry nào, test nào cần viết.
  - `notifiers/gmail.md`: tạo App Password, giới hạn gửi, định dạng subject.
  - `runbook.md`: không nhận được email (xem outbox `failed`/`dropped` bằng SQL mẫu); outbox kẹt; xoay vòng `INGEST_TOKENS`, `FLY_API_TOKEN`, App Password; kiểm tra ai-ops còn sống; trần đã chạm.
- [ ] **Step 3:** Khung mở rộng:
  - `collectors/fly/`: Dockerfile `FROM flyio/log-shipper:latest`, copy `vector/ai-ops-sink.toml` vào `/etc/vector/sinks/`; sink `http` tới `${AIOPS_INGEST_URL}/ingest/fly` với header `Authorization: Bearer ${INGEST_TOKEN}`, `encoding.codec = "json"`, batch 1 MB/5 giây; `fly.toml` app `ai-ops-collector-<org>`. README ghi rõ "chưa deploy, dùng khi ai-ops lên Fly".
  - `deploy/fly/fly.toml`: app `ai-ops`, process group `api` và `worker`, `release_command = "python scripts/migrate.py"`, region `sin`.
  - `analyzers/ai/README.md`: tóm tắt spec giai đoạn 2.
- [ ] **Step 4:** `ci.yml`: trên push và PR. Service `postgres:17-alpine`. Các bước: `uv sync --frozen`, `uv run ruff check . && uv run ruff format --check .`, `uv run mypy src`, `uv run pytest` với `DATABASE_URL` trỏ tới service.
- [ ] **Step 5:** Kiểm tra:
  - `RUN ruff check . && RUN ruff format --check . && RUN mypy src && RUN pytest`: tất cả PASS.
  - Mọi đường dẫn file nhắc tới trong README đều tồn tại. Chạy `grep -o '\`[a-z_/.-]*\.\(py\|md\|yaml\|toml\)\`' README.md` rồi kiểm tra từng file bằng `ls`.

### Task 15: Kiểm thử thật với trip-planner trên Fly (chủ dự án làm cùng)

- [ ] **Step 1:** Điều kiện: Task 13 đã deploy lên Fly, `.env` của ai-ops đã có `FLY_API_TOKEN`, `GMAIL_*`, `ALERT_RECIPIENTS_AI_TRIP_PLANNER`. Chạy `docker compose up -d --build`. `docker compose logs worker` phải có dòng cho thấy puller của `ai-trip-api` đã lưu cursor ở lần chạy đầu.
- [ ] **Step 2:** Gây một lỗi thật trên `ai-trip-api`: gọi một endpoint làm log ERROR, hoặc tạm đặt sai `TAVILY_API_KEY` rồi tạo trip. Kết quả mong đợi: email `[ai-ops][ai-trip-planner][production][ai-trip-api/…][ERROR]` tới hộp thư trong vòng 1 phút, có stacktrace và lệnh `fly logs`.
- [ ] **Step 3:** `fly deploy` lại trip-planner. Kết quả mong đợi: **không** có email nào từ các lần restart do deploy.
- [ ] **Step 4:** `fly scale count 0 -a ai-trip-api --process-group app` (hoặc dừng machine `app`) khoảng 4 phút, rồi bật lại. Kết quả mong đợi: một email `DOWN` sau khoảng 3 phút, một email `RECOVERED` sau khi bật lại.
- [ ] **Step 5:** Ghi kết quả (thời gian từ lúc lỗi đến lúc nhận email, những gì cần chỉnh) vào cuối `docs/sources/fly.md`.
