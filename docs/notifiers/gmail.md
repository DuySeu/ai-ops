# Kênh Gmail

Code: `src/aiops/notifiers/gmail/notifier.py` (gửi), `src/aiops/notifiers/gmail/render.py` (tiêu đề, thân), `src/aiops/notifiers/gmail/templates/` (bản text và HTML).

Gửi qua SMTP `smtp.gmail.com:587` với STARTTLS, đăng nhập bằng `GMAIL_USER` và `GMAIL_APP_PASSWORD`. Mỗi alert là một email gửi tới mọi người nhận của dự án, có cả phần text và HTML. Timeout 30 giây.

## Tạo App Password

1. Bật xác minh 2 bước cho tài khoản Google (Google Account → Security → 2-Step Verification). App Password chỉ có khi đã bật.
2. Mở https://myaccount.google.com/apppasswords, đặt tên (ví dụ `ai-ops`), bấm Create.
3. Google hiện mật khẩu 16 ký tự chia thành 4 nhóm. Chép vào `.env` **không có khoảng trắng**:

   ```bash
   GMAIL_USER=<địa chỉ gmail gửi>
   GMAIL_APP_PASSWORD=abcdefghijklmnop
   ```

4. `docker compose up -d api worker`, rồi `scripts/send_sample.py` để thử.

Nên dùng một tài khoản Gmail riêng cho việc gửi cảnh báo. App Password có toàn quyền với hộp thư của tài khoản đó. Nếu đổi mật khẩu tài khoản Google, mọi App Password bị thu hồi và phải tạo lại.

## Giới hạn gửi

- Tài khoản Gmail cá nhân gửi được khoảng 500 email/ngày. Vượt thì Google có thể tạm chặn việc gửi trong khoảng một ngày.
- ai-ops giữ dưới mức đó bằng hai trần, đếm theo số email đã gửi trong ngày UTC (reset lúc 00:00 UTC, tức 07:00 giờ Việt Nam):
  - `policy.daily_cap` của từng dự án, mặc định 100. Chạm trần thì gửi một email `[CAP]` rồi bỏ các alert còn lại của dự án đó đến hết ngày.
  - `GLOBAL_DAILY_CAP` của cả hệ thống, mặc định 400. Từ 90% trần tổng, email tổng hợp bị bỏ trước để chừa chỗ cho lỗi mới và `DOWN`.
- Trần đếm số email, còn Google đếm số người nhận. Nếu một dự án có nhiều người nhận thì nên hạ trần tương ứng.
- Alert bị bỏ do trần có `status = 'dropped'` và `error = 'daily cap reached'` trong `alerts_outbox`.

## Tiêu đề

| Loại | Tiêu đề |
|---|---|
| Lỗi mới | `[ai-ops][<dự án>][<môi trường>][<service>][<LEVEL>] <title>` |
| Lỗi tái phát | `[ai-ops][<dự án>][<môi trường>][<service>][<LEVEL>] [REOPENED] <title>` |
| Health hỏng | `[ai-ops][<dự án>][<môi trường>][DOWN] <url>` |
| Health hồi phục | `[ai-ops][<dự án>][<môi trường>][RECOVERED] <url> (down H:MM:SS)` |
| Tổng hợp | `[ai-ops][<dự án>][DIGEST] <n> issue có lần lặp mới` |
| Chạm trần | `[ai-ops][<dự án>][CAP] Đã chạm trần <n> email/ngày, tạm dừng đến 00:00 UTC` |

`<title>` là `<loại exception>: <message> (<file>:<hàm>)` khi có traceback, hoặc 120 ký tự đầu của message. Ví dụ: `[ai-ops][ai-trip-planner][production][ai-trip-api/worker][ERROR] OpenRouterError: 429 (/app/src/agent/orchestrator.py:plan)`.

Lọc thư trong Gmail theo `subject:[ai-ops]`, hoặc `subject:[DOWN]` để đánh dấu quan trọng.

## Thân email

Lỗi mới và tái phát có: dự án, môi trường, service, instance, region, level, lần đầu và gần nhất (giờ `DISPLAY_TIMEZONE`), số lần, các trường `context.*`, message, stacktrace (50 dòng cuối), và lệnh gợi ý (`fly logs -a <app> -i <instance>`). Payload đi qua `redact_payload()` trước khi render: giá trị trông như key, token, mật khẩu, `Bearer ...`, `sk-...`, mật khẩu trong URL và toạ độ `lat`/`lon` bị che.

## Lỗi hay gặp

- **`gmail send failed: Unexpected EOF received`**: thường là sai `GMAIL_USER` hoặc `GMAIL_APP_PASSWORD` (dùng mật khẩu tài khoản thay vì App Password, App Password đã bị thu hồi, hoặc có khoảng trắng). Gmail từ chối AUTH PLAIN, aiosmtplib thử tiếp AUTH LOGIN và Gmail đóng kết nối, nên lỗi hiện ra là EOF chứ không phải `535 authentication failed`. Tạo App Password mới và thử lại.
- **`gmail send failed: ... timed out` hoặc `Connection refused`**: mạng chặn cổng 587 (một số mạng công ty, VPN).
- **Email vào Spam**: đánh dấu "Không phải spam" một lần, hoặc tạo filter `from:<địa chỉ gửi>` → Never send to Spam.

Xem thêm [../runbook.md](../runbook.md).
