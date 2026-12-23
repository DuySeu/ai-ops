# Mail lỗi trình bày như GitHub issue, có cách tái hiện

Trạng thái: chờ duyệt. Cỡ việc: thay đổi nhỏ, chỉ trong repo `ai-ops`.

Ký hiệu: **(chủ dự án)** là điều bạn đã quyết, **(đề xuất)** là lựa chọn của người thiết kế, sửa được.

## Mục đích

Chủ dự án tự đọc mail và tự sửa lỗi. Mail phải đủ để chạy lại lỗi trên máy mình, không phải đi tìm xem request nào gây ra nó. **(chủ dự án)**

## Phạm vi

Làm:

- Mail `new` và `reopened` trình bày như một GitHub issue, có mục "Cách tái hiện". **(chủ dự án)**
- Quy định các trường app cần ghi vào `ctx` để ai-ops dựng được lệnh chạy lại.
- `send_sample.py` gửi lỗi thử có đủ các trường.

Không làm:

- Tạo issue thật trên GitHub.
- Dùng AI để đoán nguyên nhân hoặc các bước.
- Sửa `ai-trip-api`: việc riêng, làm khi có code của nó.
- Đổi mail `digest`, `down`, `recovered`, `cap_reached`, đổi tiêu đề mail, đổi database.

Coi là hỏng nếu: mail đưa ra các bước bịa đặt, để lộ secret, hoặc phần tái hiện bị lỗi làm mất cả mail cảnh báo.

## Các hướng đã cân nhắc

| Hướng | Đánh đổi |
| --- | --- |
| A. Chỉ sửa cách trình bày | Nhanh nhất, nhưng vẫn phải tự tìm request gây lỗi |
| **B. App ghi thêm đầu vào, mail dựng lệnh chạy lại** | **Đã chọn (chủ dự án).** Có đúng đầu vào gây lỗi, nhưng app cũng phải sửa |
| C. AI viết các bước từ stacktrace | Không cần sửa app, nhưng có thể sai, tốn phí và phải gửi log cho bên thứ ba |

## Mail trông như thế nào

Tiêu đề mail giữ nguyên như hiện tại. Thân mail khi có đủ dữ liệu:

```text
src.planner.errors.PlannerError: upstream model returned no itinerary (service.py:plan)  #12
[Open] [ERROR] [production] [ai-trip-api/app]

## Mô tả
send_sample: trip planning failed
Vị trí: /app/src/planner/service.py, hàm plan
Số lần: 1 · Lần đầu: 2026-12-23 10:15:02 (GMT+7) · Gần nhất: 2026-12-23 10:15:02 (GMT+7)

## Cách tái hiện
1. Chạy app ở local.
2. Gửi lại request đã gây lỗi (chạy trong Git Bash, đổi cổng nếu cần):

   curl -g -X POST 'http://localhost:8000/trips' \
     -H 'Content-Type: application/json' \
     --data-raw '{"destination": "Đà Nẵng", "days": 3, "lat": "***"}'

3. Kết quả lúc xảy ra lỗi: PlannerError: upstream model returned no itinerary

Lưu ý: giá trị *** đã bị che, hãy thay bằng giá trị thử. Header đăng nhập không được ghi lại.

## Stacktrace
Traceback (most recent call last): ...

## Môi trường
Dự án: ai-trip-planner
Instance: 17811e6f
Region: sin
request_id: 9f2c...

## Xem log
fly logs -a ai-trip-api -i 17811e6f
```

Khi thiếu dữ liệu, mục tái hiện chỉ ghi:

```text
## Cách tái hiện
Chưa đủ dữ liệu để tái hiện: log không có thông tin request.
Bắt đầu từ vị trí lỗi ở trên, request_id trong mục Môi trường và lệnh ở mục Xem log.
```

- `#12` là id issue trong Postgres của ai-ops, không phải số trên GitHub.
- Nhãn đầu là `Open`, hoặc `Reopened` với lỗi tái phát.
- Bản HTML hiện nhãn thành ô màu, lệnh và stacktrace nằm trong khối code. Bản text cùng nội dung.
- Lỗi không có stacktrace thì bỏ mục Stacktrace. Vị trí khi đó lấy từ `file`, `line`, `func` của dòng log.

## Trường app cần ghi vào `ctx`

| Trường | Nội dung |
| --- | --- |
| `http_method` | `GET`, `POST`, `PUT`, `PATCH` hoặc `DELETE` |
| `http_path` | Đường dẫn kèm query string, bắt đầu bằng `/` |
| `http_body` | Body dạng **chuỗi JSON** (kết quả của `json.dumps`), tối đa 8 KB; dài hơn thì bỏ trống |

- `http_body` phải là chuỗi: ai-ops gọi `str()` trên mọi giá trị trong `ctx`, nên một dict sẽ thành cú pháp Python chứ không còn là JSON.
- App không ghi header, mật khẩu hay nội dung riêng tư của người dùng vào các trường này. ai-ops chỉ che khi gửi mail; Postgres của ai-ops lưu nguyên bản tới khi hết hạn (mặc định 30 ngày).

## Quy tắc dựng lệnh

- Cần `http_method` và `http_path` hợp lệ. Thiếu hoặc sai thì dùng bản "chưa đủ dữ liệu".
- `POST`, `PUT`, `PATCH` mà không có body, hoặc body không phải JSON: vẫn có lệnh, không kèm body, và ghi chú rằng log không có body.
- Mọi giá trị được bọc bằng `shlex.quote`. Path và body do người dùng của app gửi lên, còn lệnh thì được copy vào terminal, nên không được để chúng chạy thành lệnh khác. Dùng `--data-raw` để body bắt đầu bằng `@` không bị hiểu là tên file.
- Ba trường `http_*` không lặp lại trong mục Môi trường.
- Host là hằng số `http://localhost:8000`. **(đề xuất)**

## Che thông tin nhạy cảm

Quy tắc che hiện tại chạy regex trên chuỗi, nên biến `"password":"x"` thành `"password":***`, không còn là JSON hợp lệ. Vì vậy `http_body` được đọc thành JSON, che theo từng khoá, rồi ghi lại thành JSON. Body không phải JSON thì che như chuỗi thường.

Quy tắc hiện tại che secret và toạ độ, **không** che tên, email hay nội dung tin nhắn. Việc loại các dữ liệu đó thuộc về app.

## Thay đổi trong code

| File | Thay đổi |
| --- | --- |
| `src/core/repro.py` (mới) | Hàm thuần: từ `context` ra lệnh `curl` và ghi chú, hoặc `None` |
| `src/core/redact.py` | Che `http_body` theo cấu trúc JSON |
| `src/processing.py` | Thêm `file`, `line`, `function` của log và của exception vào payload |
| `src/notifiers/gmail/render.py` | `new` và `reopened` dùng template riêng |
| `src/notifiers/gmail/templates/issue.{html,txt}.j2` (mới) | Bố cục kiểu issue; `alert.*` giữ cho các loại mail khác |
| `scripts/send_sample.py` | Thêm ba trường `http_*`; thêm `--new` để tạo issue mới, vì chạy lại lỗi cũ thì không có mail ngay |
| `docs/adding-a-project.md`, `docs/notifiers/gmail.md` | Ghi quy định `ctx` và bố cục mail |

Alert đang nằm sẵn trong outbox lúc nâng cấp thiếu các trường mới, nên render phải chấp nhận thiếu.

## Kiểm tra

- Unit: đủ dữ liệu; thiếu method hoặc path; method lạ; POST không có body; body không phải JSON; body chứa dấu nháy đơn, `$(...)`, `@`; body có mật khẩu và toạ độ sau khi che vẫn là JSON hợp lệ.
- Render: đủ các mục, đúng nhãn `Reopened`, HTML được escape, payload cũ vẫn render được.
- Các test của bốn loại mail còn lại vẫn qua mà không phải sửa.
- Chạy thật: `send_sample.py --new`, mở mail trong Gmail xem cả bố cục và lệnh.

## Giới hạn

- Tới khi `ai-trip-api` ghi các trường `http_*`, mail lỗi thật sẽ hiện "chưa đủ dữ liệu".
- Lỗi trong tác vụ nền, hết bộ nhớ hoặc process thoát không có request, nên cũng vậy.
- Lỗi phụ thuộc dữ liệu trong database hoặc dịch vụ ngoài có thể không lặp lại khi chạy lệnh.
- Mỗi issue chỉ gửi mail khi mới hoặc tái phát, nên lệnh ứng với lần lỗi đó, không phải mọi lần lặp.
