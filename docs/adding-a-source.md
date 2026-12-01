# Thêm một nguồn log

Nguồn log là adapter trong `src/aiops/sources/<tên>/`. Nó biến dữ liệu của nhà cung cấp thành `LogEvent` (`src/aiops/core/models.py`). Phần còn lại (lọc, gom issue, outbox, gửi) dùng chung. Không sửa `core/`.

Có hai kiểu, theo protocol trong `src/aiops/core/ports.py`:

- **pull** (`PullSource`): worker gọi `poll()` theo chu kỳ, adapter tự gọi API của nhà cung cấp. Ví dụ `src/aiops/sources/fly/puller.py`.
- **push** (`PushParser`): collector bên ngoài gửi lô log tới `POST /ingest/<tên>`, adapter chỉ parse. Ví dụ `FlyPushParser` trong `src/aiops/sources/fly/parser.py`.

Một nguồn có thể có cả hai, dùng chung một parser như `fly`.

## 1. Tìm hiểu nguồn trước

Viết một script nhỏ trong `scripts/` để gọi API thật, giống `scripts/fly_logs_spike.py`, rồi ghi lại vào `docs/sources/<tên>.md`: URL, xác thực, format, phân trang, lần đầu gọi trả gì, dòng log nền tảng (crash, OOM, restart) trông thế nào. Lưu vài trang thật vào `tests/fixtures/<tên>/` sau khi xoá IP, id người dùng, token.

## 2. Parser

Tạo `src/aiops/sources/<tên>/parser.py` với một hàm thuần đổi một dòng thành `LogEvent`. Các trường cần điền đúng:

- `project_id`, `environment`: lấy từ cấu hình (pull) hoặc `route_app()` trong `src/aiops/config/projects.py` (push).
- `source`: tên nguồn. `service`: tên hiện trong email và là một phần của fingerprint, nên phải ổn định (Fly dùng `<app>/<process_group>`).
- `source_id`: id ổn định của dòng log. Bảng `events` có `UNIQUE (project_id, source, source_id)`, nên đọc lại một dòng sẽ không đếm hai lần, không gửi hai email. Nguồn không có id thì tự sinh từ nội dung (`FlyPushParser` dùng sha1 của `timestamp|instance|message`). Để `None` thì không chống trùng được.
- `level`: event dưới `WARNING` không được lưu, từ `ERROR` trở lên mới cảnh báo. Sự kiện nền tảng nghiêm trọng thì đặt `CRITICAL` và `platform_kind` (ví dụ `"oom"`), vì fingerprint của chúng dựa trên `platform_kind`.
- `exception`: với traceback Python dùng `parse_python_traceback()` (`src/aiops/core/traceback_parse.py`). File và tên hàm của frame cuối là phần chính của fingerprint.
- `hint`: lệnh gợi ý để xem thêm, hiện ở cuối email (Fly: `fly logs -a <app> -i <instance>`).
- `raw`: dòng gốc, cắt ngắn (Fly giữ tối đa 16 KB).

Parser không được raise với dòng hỏng (JSON lỗi, dòng quá dài): lưu thành text. Push parser thì raise `ValueError` khi cả lô sai hình dạng, API sẽ trả 422.

## 3. Pull source

Class có `name`, `interval_s`, `async def poll(self) -> list[LogEvent]` và `async def commit(self) -> None`. Worker gọi `commit()` sau khi đã ghi xong các event của `poll()`; cursor mới chỉ được lưu ở đó, nên ghi lỗi thì lần poll sau đọc lại. Cursor lưu bằng `get_cursor` / `set_cursor` trong `src/aiops/storage/repositories/cursors.py`, khoá theo `(project_id, source, key)`. Theo cách của `FlyPuller`:

- Lần đầu chưa có cursor thì chỉ lưu vị trí hiện tại, không đọc backlog.
- Lỗi HTTP hoặc timeout thì raise và giữ nguyên cursor. Vòng `run_every` của worker sẽ ghi log và chờ lâu dần.
- Đọc nhiều trang trong một lần gọi khi trang đầy, có giới hạn số trang.

## 4. Cấu hình trong yaml

Thêm model vào `src/aiops/config/projects.py` và đưa vào union `SourceConfig`:

```python
class DockerSourceConfig(_StrictModel):
    type: Literal["docker"]
    apps: list[str] = Field(min_length=1)
    poll_interval_s: float = Field(default=5, gt=0)


SourceConfig = Annotated[FlySourceConfig | DockerSourceConfig, Field(discriminator="type")]
```

`load_projects()` (kiểm tra một app chỉ thuộc một dự án) và `route_app()` hiện đọc `source.apps` của mọi nguồn. Nguồn mới nên có trường `apps`, hoặc phải sửa hai hàm đó.

## 5. Đăng ký

Trong `src/aiops/sources/registry.py`:

- Pull: thêm vào `build_pull_sources()` một vòng tạo puller cho mỗi `(dự án, môi trường, app)` có `source.type == "<tên>"`. Credential lấy từ `Settings` (`src/aiops/settings.py`), thiếu thì raise `ConfigError` để worker dừng ngay. Thêm biến mới vào `.env.example`.
- Push: thêm `"<tên>": <Tên>PushParser(projects)` vào `build_push_parsers()`. Route `POST /ingest/<tên>` tự có, dùng chung `INGEST_TOKENS`.

Worker tự chạy mọi pull source mà registry trả về, không cần sửa `src/aiops/workers/main.py`.

## 6. Test

Theo các test của Fly:

- Unit cho parser với fixture thật (`tests/unit/sources/test_fly_parser.py`): dòng JSON, dòng text, dòng hỏng và quá dài, sự kiện nền tảng, dừng có kế hoạch không thành `CRITICAL`.
- Unit cho client HTTP với `httpx.MockTransport` (`tests/unit/sources/test_fly_client.py`).
- Integration cho puller với Postgres thật (`tests/integration/test_fly_puller.py`): lần đầu bỏ backlog, đi tiếp theo cursor, giữ cursor khi lỗi HTTP hoặc timeout.
- Nếu có push: thêm một case vào `tests/integration/test_api.py`.

Chạy lint và test như trong README (mục Dev).
