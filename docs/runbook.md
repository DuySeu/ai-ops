# Runbook

Mọi lệnh chạy từ root của repo. SQL chạy trong container `db`:

```bash
docker compose exec db psql -U aiops -d aiops
```

(Đổi `aiops` nếu `.env` đặt `AIOPS_DB_USER`/`AIOPS_DB_NAME` khác.) Thời gian trong DB là UTC.

## Kiểm tra ai-ops còn sống

```bash
docker compose ps
curl -s http://localhost:8100/health
curl -s http://localhost:8100/ready
docker compose logs --tail 50 worker
```

- `api`, `worker`, `db` phải `Up`. `worker` ở trạng thái `Restarting` nghĩa là nó thoát ngay khi khởi động, thường do lỗi cấu hình (xem "Worker khởi động lại liên tục").
- `/ready` trả `{"success":true,"data":{"status":"ready"},...}` khi DB trả lời, `503` khi không.
- Worker chạy bình thường chỉ in các dòng `loop ... every ...` lúc khởi động và một dòng `outbox <id> sent: ...` cho mỗi email gửi được (request của httpx không được log). Lỗi thì có `loop <tên> failed`, `outbox <id> send failed` hoặc `outbox <id> failed`. `health ... local network down? not counted` nghĩa là máy mất mạng, lần probe đó không được tính.
- Kiểm tra cả đường đi tới hộp thư: `PYTHONPATH=src uv run python scripts/send_sample.py`, rồi chờ email (lần đầu là lỗi mới; các lần sau rơi vào email tổng hợp).

Puller có đang đọc log không:

```sql
SELECT project_id, source, key, cursor, updated_at FROM source_cursors;
```

`updated_at` chỉ đổi khi có dòng log mới, nên app ít log thì đứng yên là bình thường.

Health probe:

```sql
SELECT project_id, url, consecutive_failures, is_down, first_failure_at, last_checked_at
FROM health_state;
```

`last_checked_at` phải mới trong khoảng `interval_s` gần nhất.

## Không nhận được email

1. Xem outbox trong ngày:

   ```sql
   SELECT id, project_id, channel, kind, status, attempts, next_attempt_at, error, created_at
   FROM alerts_outbox
   WHERE created_at > now() - interval '1 day'
   ORDER BY id DESC LIMIT 50;
   ```

   - Không có dòng nào: lỗi không tới được outbox. Xem event có được lưu không (bước 2).
   - `sent`: ai-ops đã gửi xong. Tìm trong Spam, hoặc kiểm tra `ALERT_RECIPIENTS_<PROJECT>`.
   - `pending` với `attempts > 0`: đang thử lại, `error` ghi lý do (xem "Outbox kẹt").
   - `failed`: gửi lỗi 10 lần, hoặc không có người nhận, hoặc render lỗi. `error` ghi lý do.
   - `dropped`, `error = 'daily cap reached'`: chạm trần (xem "Chạm trần").

2. Event có được lưu không:

   ```sql
   SELECT ts, level, service, left(message, 120) AS message, issue_id
   FROM events WHERE project_id = 'ai-trip-planner'
   ORDER BY ts DESC LIMIT 20;
   ```

   `level` là số: 30 WARNING, 40 ERROR, 50 CRITICAL. Không có event nào thì xem puller (`loop fly <dự án>/<app> failed` trong log worker, `source_cursors`) hoặc app có thật sự ghi log mức ERROR không. Event có mà `issue_id` rỗng nghĩa là level dưới ERROR. Event bị bỏ do `ignore` thì không được lưu.

3. Lỗi đã có issue `open` từ trước thì chỉ được gom vào email tổng hợp, không gửi riêng:

   ```sql
   SELECT id, status, count, pending_count, first_seen, last_seen, left(title, 100) AS title
   FROM issues WHERE project_id = 'ai-trip-planner'
   ORDER BY last_seen DESC LIMIT 20;
   ```

## Outbox kẹt

Dispatcher chạy 5 giây một lần và lấy dòng `pending` có `next_attempt_at <= now()`. Dòng nằm lâu ở `pending` thường vì:

- `error = 'no notifier configured for channel ...'`: thiếu credential của kênh, thử lại mỗi 10 phút. Bình thường worker đã dừng từ lúc khởi động nếu thiếu, nên hiếm gặp.
- `error` bắt đầu bằng `gmail send failed`: đang backoff (30 giây, 1, 2, 4, 8, 16 phút, rồi 30 phút), lần thứ 10 (khoảng 2,5 giờ sau lần đầu) vẫn lỗi thì `failed`.
- Worker không chạy: `docker compose ps`.

Sửa xong nguyên nhân thì gửi lại ngay:

```sql
-- dòng đang chờ backoff
UPDATE alerts_outbox SET next_attempt_at = now() WHERE status = 'pending';
-- dòng đã failed, gửi lại từ đầu
UPDATE alerts_outbox SET status = 'pending', attempts = 0, next_attempt_at = now(), error = NULL
WHERE status = 'failed' AND created_at > now() - interval '1 day';
```

Dòng đã `sent`, `failed`, `dropped` được xoá sau 7 ngày.

## Chạm trần

Số email đã gửi hôm nay (ngày UTC):

```sql
SELECT project_id, channel, count(*) FROM alerts_outbox
WHERE status = 'sent' AND kind <> 'cap_reached' AND sent_at >= date_trunc('day', now() AT TIME ZONE 'UTC') AT TIME ZONE 'UTC'
GROUP BY project_id, channel;
```

- Trần dự án (`policy.daily_cap`, mặc định 100): có một email `[CAP]`, các alert sau đó `dropped` đến 00:00 UTC (07:00 giờ Việt Nam). Issue và event vẫn được lưu bình thường.
- Trần tổng (`GLOBAL_DAILY_CAP`, mặc định 400): từ 90% thì email tổng hợp bị bỏ, đủ 100% thì mọi alert bị bỏ.
- Chạm trần thường do một lỗi tạo ra rất nhiều fingerprint khác nhau (message chứa giá trị thay đổi mà không bị chuẩn hoá). Xem các issue mới nhất, thêm `ignore` hoặc sửa log của app.
- Muốn nâng trần: sửa `daily_cap` trong yaml rồi `docker compose up -d --build`, hoặc `GLOBAL_DAILY_CAP` trong `.env` rồi `docker compose up -d api worker`. Giữ trần tổng dưới khoảng 500 (giới hạn của Gmail).

## Xoay vòng secret

Sau khi sửa `.env`: `docker compose up -d api worker`.

- **`INGEST_TOKENS`**: thêm token mới vào cuối danh sách (`old,new`), khởi động lại `api`, chuyển các collector sang token mới, rồi xoá token cũ và khởi động lại lần nữa. `scripts/send_sample.py` dùng token đầu tiên.
- **`FLY_API_TOKEN`**: `fly tokens create readonly`, đặt vào `.env` trong ngoặc kép, khởi động lại `worker`. Kiểm tra `docker compose logs worker` không có `loop fly ... failed` với `401`, rồi thu hồi token cũ (`fly tokens list`, `fly tokens revoke <id>`).
- **`GMAIL_APP_PASSWORD`**: tạo App Password mới ([notifiers/gmail.md](notifiers/gmail.md)), đặt vào `.env`, khởi động lại `worker`, gửi thử bằng `scripts/send_sample.py`, rồi xoá App Password cũ ở https://myaccount.google.com/apppasswords.

## Lỗi hay gặp

**Worker khởi động lại liên tục.** `docker compose logs worker` có `ai-ops worker: config error: ...`. Nguyên nhân thường gặp:

- `env var ALERT_RECIPIENTS_<PROJECT> is missing or empty`: thêm biến vào `.env`.
- `no notifier configured (credentials missing?): <dự án> -> gmail`: thiếu `GMAIL_USER` hoặc `GMAIL_APP_PASSWORD`.
- `FLY_API_TOKEN is required by the fly sources`: thiếu token Fly.
- `<file>.yaml: ...`: yaml sai, thông báo ghi rõ trường nào.

Compose có `restart: unless-stopped` nên sẽ thử lại mãi. Sửa `.env` rồi `docker compose up -d api worker`.

**`gmail send failed: Unexpected EOF received`.** Sai `GMAIL_USER` hoặc `GMAIL_APP_PASSWORD`. Gmail đóng kết nối khi aiosmtplib thử AUTH LOGIN sau khi AUTH PLAIN bị từ chối, nên không thấy lỗi xác thực rõ ràng. Tạo App Password mới (không có khoảng trắng) và thử lại.

**Giá trị trong `.env` bị cắt.** Giá trị có khoảng trắng phải để trong ngoặc kép. `FLY_API_TOKEN` luôn có khoảng trắng (`FlyV1 fm2_...`). Thiếu ngoặc thì token có thể bị đọc sai và Fly trả `401`.

**`loop fly <dự án>/<app> failed` với `401`/`403`.** Token Fly sai, hết hạn hoặc bị thu hồi. Token được gửi nguyên văn trong header `Authorization`, không thêm `Bearer`.

**Cổng Postgres.** Postgres của ai-ops mở ở `localhost:15433`, vì Windows (Hyper-V) giữ dải 5433–5532 và 5432 là của trip-planner. Đổi bằng `AIOPS_DB_PORT` và sửa `DATABASE_URL` cho khớp.

**`password authentication failed` khi migrate.** Postgres chỉ đọc `AIOPS_DB_*` lần đầu tạo volume. Đặt lại giá trị cũ, hoặc xoá volume (mất toàn bộ dữ liệu): `docker compose down -v`, rồi `docker compose up -d --build`.

**Email ghi service `ai-trip-api/unknown`.** Log của Fly không có process group, nên puller tra Machines API theo machine id. Machine đã bị huỷ (machine của `release_command`, deploy cũ) không còn trong danh sách nên thành `unknown`. Event đẩy qua `/ingest/fly` (gồm cả `scripts/send_sample.py`) luôn là `unknown`, vì đường push không tra Machines API.

**Email "has failed" của Fly không có.** Đúng như thiết kế: dòng `Health check ... has failed` của Fly chỉ được lưu ở mức WARNING, vì nó xuất hiện ở mọi lần boot. App sập thật thì health probe của ai-ops gửi `DOWN`.

**Mất log sau khi tắt máy lâu.** Puller đọc tiếp từ cursor, tối đa 10 trang 100 dòng mỗi chu kỳ 5 giây. Fly chỉ giữ log một thời gian ngắn, nên phần quá cũ có thể không còn. Cursor chỉ được lưu sau khi event đã ghi vào DB, nên ghi lỗi thì chu kỳ sau đọc lại các dòng đó.

**Bắt đầu đọc lại từ hiện tại** (bỏ qua backlog, ví dụ sau khi tắt máy nhiều ngày):

```sql
DELETE FROM source_cursors WHERE project_id = 'ai-trip-planner' AND source = 'fly';
```

Lần poll sau puller coi như chạy lần đầu: lưu vị trí hiện tại, không đọc log cũ.
