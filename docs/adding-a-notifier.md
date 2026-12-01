# Thêm một kênh cảnh báo

Kênh cảnh báo là adapter trong `src/aiops/notifiers/<tên>/`, theo protocol `Notifier` trong `src/aiops/core/ports.py`. Outbox, trần, thử lại và redact đã có sẵn trong `src/aiops/dispatch.py`. Không sửa `core/`, không cần migration (cột `channel` của `alerts_outbox` là `text`).

## 1. Class notifier

Tạo `src/aiops/notifiers/<tên>/notifier.py`:

```python
class TelegramNotifier:
    channel = "telegram"

    # Keep the bot token and the HTTP client
    def __init__(self, bot_token: str, http: httpx.AsyncClient) -> None: ...

    # Render the alert and send it to every chat id
    async def send(self, alert: Alert, recipients: Sequence[str]) -> None:
        ...
        # mọi lỗi gửi phải thành NotifyError để dispatcher thử lại
        raise NotifyError(f"telegram send failed: {exc}") from exc
```

- `send()` nhận `Alert` với `payload` **đã qua `redact_payload()`**. Không cần redact lại, nhưng cũng đừng thêm dữ liệu chưa redact vào tin.
- Lỗi mạng, lỗi xác thực, lỗi phía nhà cung cấp: raise `NotifyError`. Dispatcher thử lại sau 30 giây, 1 phút, 2 phút... tối đa 30 phút, sau 10 lần (khoảng 2,5 giờ) thì `failed`.
- Lỗi khi render (`ValueError`, `KeyError`, `TypeError`, `AttributeError`, `TemplateError` của Jinja2) thì dispatcher đánh `failed` luôn, không thử lại.
- Nhận hàm gửi hoặc HTTP client qua constructor để test truyền bản giả, như `GmailNotifier` nhận `send=`.

## 2. Nội dung theo từng loại alert

`alert.kind` là một `AlertKind`. Các khoá trong `payload`:

| Loại | Khoá |
|---|---|
| `new`, `reopened` | `environment`, `service`, `level`, `title`, `message`, `exception` (`type`, `message`, `stacktrace` tối đa 50 dòng cuối) hoặc `null`, `context`, `instance`, `region`, `first_seen`, `last_seen`, `count`, `hint`, `issue_id` |
| `down` | `environment`, `url`, `since`, `failures`, `last_error` |
| `recovered` | `environment`, `url`, `downtime_s` |
| `digest` | `issues`: danh sách `title`, `service`, `new_count`, `total_count`, `last_seen` |
| `cap_reached` | `cap` |

Mọi loại có `project_id`. Thời gian là chuỗi ISO 8601 UTC, hiển thị theo `DISPLAY_TIMEZONE`. Cách Gmail dựng tiêu đề và thân ở `src/aiops/notifiers/gmail/render.py` là mẫu tốt để chép.

## 3. Credential và đăng ký

- Thêm biến vào `Settings` (`src/aiops/settings.py`, dùng `SecretStr` cho secret) và vào `.env.example` kèm comment.
- Trong `src/aiops/notifiers/registry.py`:
  - thêm `TelegramNotifier.channel` vào `known_channels()`, để yaml được phép dùng tên kênh này;
  - trong `build_notifiers()`, tạo notifier khi đủ credential.

Dự án dùng kênh mà credential chưa đặt thì worker dừng ngay lúc khởi động (`no notifier configured`).

## 4. Dùng trong dự án

```yaml
notify:
  - channel: gmail
    to_env: ALERT_RECIPIENTS_MY_APP
  - channel: telegram
    to_env: TELEGRAM_CHATS_MY_APP      # danh sách cách nhau bằng dấu phẩy
```

Người nhận của mỗi kênh đọc từ biến `to_env`, tách theo dấu phẩy. Mỗi alert thành một dòng outbox cho mỗi kênh, nên một kênh lỗi không chặn kênh kia. Trần email/ngày tính riêng theo từng kênh.

## 5. Test

- Unit cho notifier với hàm gửi giả: dựng đúng tin, lỗi mạng và lỗi xác thực thành `NotifyError` (mẫu: `tests/unit/notifiers/test_gmail_notifier.py`).
- Unit cho phần render với từng `AlertKind` (mẫu: `tests/unit/notifiers/test_gmail_render.py`).
- Viết `docs/notifiers/<tên>.md`: cách lấy credential, giới hạn gửi của nhà cung cấp, định dạng tin.
