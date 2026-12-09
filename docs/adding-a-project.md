# Thêm một dự án

Một dự án là một file `projects/<id>.yaml`. Không cần sửa code.

## 1. App ghi log thế nào

ai-ops đọc được cả log text, nhưng log JSON một dòng cho kết quả tốt hơn nhiều: có level thật, logger, file, hàm, cả traceback trong một dòng và các trường ngữ cảnh. Các trường ai-ops đọc (xem `parse_fly_line` trong `src/sources/fly/parser.py`):

```json
{"ts": "2026-11-30T11:19:18.771Z", "level": "ERROR", "logger": "src.api.routes.trips",
 "file": "src/api/routes/trips.py", "line": 88, "func": "create_trip",
 "msg": "trip planning failed", "exc": "Traceback (most recent call last): ...",
 "ctx": {"request_id": "..."}}
```

Module logging chung của Lab (`skillkit/project/logger.py`, cũng là `src/logger.py` của ai-ops) ghi đúng định dạng này khi `ENVIRONMENT=production`; roamly (app `ai-trip-api`) bật nó bằng `ENVIRONMENT = "production"` trong `[env]` của `fly.toml`. Với log text, level được đoán từ từ khoá đầu tiên (`ERROR`, `CRITICAL`, `WARNING`...) hoặc tên exception dạng `SomeError:`. Mỗi dòng của traceback text là một event riêng.

## 2. Viết `projects/<id>.yaml`

`id` gồm chữ thường, số và `-`, dài 2–63 ký tự, và phải trùng tên file. Khoá lạ bị báo lỗi.

```yaml
id: my-app
environments:
  production:                      # tên môi trường tuỳ ý, hiện trong email
    sources:
      - type: fly
        apps: [my-app-api]         # một hoặc nhiều app Fly
        poll_interval_s: 5         # mặc định 5
    health_checks:
      - url: https://my-app-api.fly.dev/ready
        interval_s: 60             # mặc định 60
        timeout_s: 10              # mặc định 10
        failures_before_alert: 3   # mặc định 3
notify:
  - channel: gmail
    to_env: ALERT_RECIPIENTS_MY_APP
policy:
  daily_cap: 100                   # email/ngày của dự án, mặc định 100
  digest_interval_min: 30          # khoảng cách giữa hai email tổng hợp, mặc định 30
  retention_days: 30               # giữ event và issue đã resolve, mặc định 30
  resolve_after_h: 24              # issue im lặng bao lâu thì resolved, mặc định 24
ignore:
  - logger: uvicorn.access         # bỏ mọi event của logger này
  - message_regex: "client disconnected"
  - logger: httpx
    message_regex: "^HTTP Request"  # cả hai điều kiện cùng khớp
```

- `environments` cần ít nhất một môi trường. `sources` và `health_checks` có thể rỗng.
- Một app Fly chỉ thuộc về một dự án. Khai báo trùng thì process dừng và báo dự án nào đã dùng app đó.
- `health_checks` nên trỏ tới endpoint có kiểm tra phụ thuộc (ví dụ `/ready` kiểm tra DB), không chỉ "process còn sống".
- `ignore` chỉ áp lên việc lưu và cảnh báo. Event bị bỏ không được ghi vào DB.
- `notify[].channel` phải là kênh đã đăng ký (hiện chỉ có `gmail`). `to_env` là tên biến môi trường chứa người nhận.

## 3. Thêm người nhận vào `.env`

```bash
ALERT_RECIPIENTS_MY_APP=a@example.com,b@example.com
```

Không ghi địa chỉ vào yaml. Biến thiếu hoặc rỗng thì `api` và `worker` dừng lúc khởi động.

## 4. Kiểm tra và chạy

Kiểm tra cấu hình trước khi build:

```bash
PYTHONPATH=src UV_PROJECT_ENVIRONMENT=../.venv uv run --no-sync python -c "from config.projects import load_projects; from notifiers.registry import known_channels; from settings import load_settings, runtime_env; print(list(load_projects(load_settings().projects_dir, runtime_env(), known_channels())))"
```

Rồi chạy lại (thư mục `projects/` được copy vào image nên cần `--build`):

```bash
docker compose up -d --build
docker compose logs --tail 30 worker
```

Worker in một dòng `loop fly <dự án>/<app> every ...s` cho mỗi app và `loop health <id>/<env> <url> every ...s` cho mỗi health check. Lần chạy đầu puller chỉ lưu cursor, không đọc lại log cũ.

## Bỏ một dự án

Xoá file yaml và chạy `docker compose up -d --build`. Dữ liệu cũ (issue, event, outbox, cursor) vẫn nằm trong DB. Muốn xoá hẳn:

```bash
docker compose exec db psql -U aiops -d aiops -c "DELETE FROM projects WHERE id = 'my-app'"
```

Các bảng khác tham chiếu `projects` với `ON DELETE CASCADE`, nên lệnh trên xoá luôn mọi dữ liệu của dự án.
