# Nguồn log Fly.io

Kết quả spike Task 1 (2026-11-30), chạy `scripts/fly_logs_spike.py ai-trip-api` với token chỉ đọc.
Mọi mục ghi "đã thấy" là quan sát trên log thật của `ai-trip-api` (region `sin`, 2 process
group `app` + `worker`, có `release_command` chạy migration). Mục ghi "chưa kiểm chứng" lấy từ
tài liệu/cộng đồng Fly, có link nguồn.

## Endpoint và xác thực

- `GET https://api.fly.io/api/v1/apps/<app>/logs[?next_token=<token>]` → `200`, JSON.
- Header: `Authorization: <FLY_API_TOKEN nguyên văn>`. Token do `fly tokens create readonly` sinh ra
  đã có sẵn tiền tố `FlyV1 ` (dạng `FlyV1 fm2_...`), nên gửi nguyên giá trị là chạy. Client
  **không** được thêm `Bearer ` phía trước. Nếu một token khác không có tiền tố thì dùng `FlyV1 <token>`.
- Machines API dùng đúng header đó: `GET https://api.machines.dev/v1/apps/<app>/machines` → `200`.

## Cấu trúc một trang

```json
{
  "data": [
    {
      "id": "0000000000000000<32 hex>-1796036014599463182",
      "type": "logs",
      "attributes": {
        "timestamp": "2026-11-30T10:53:34.599463182Z",
        "message": "Pulling container image ...",
        "level": "info",
        "instance": "e820794ce74518",
        "region": "sin",
        "meta": {
          "region": "sin",
          "instance": "e820794ce74518",
          "event": {"provider": "runner"},
          "http": null, "error": null, "url": null
        }
      }
    }
  ],
  "meta": {"next_token": "1796036483053990462"}
}
```

| Trường `FlyLogLine` | Đường dẫn JSON | Ghi chú |
|---|---|---|
| `id` | `data[].id` | `<hex cố định theo app>-<timestamp ns>`. Duy nhất trong 875 dòng đã kéo. Dùng làm `source_id`. |
| `timestamp` | `data[].attributes.timestamp` | RFC 3339, độ chính xác nano giây, hậu tố `Z`. Đôi khi chỉ 8 chữ số lẻ (`...48.92388817Z`): bỏ số 0 ở cuối, nên phải parse tới 9 chữ số lẻ và cắt về micro giây. |
| `message` | `data[].attributes.message` | Chuỗi. Dòng của init Fly có mã màu ANSI (`\u001b[32m INFO\u001b[0m ...`). |
| `level` | `data[].attributes.level` | `info` / `warn` / `error`. **Với `provider == "app"` thì luôn là `info`**, kể cả dòng `| WARNING |` hay traceback. Chỉ `health` mới có `warn`/`error` thật. |
| `instance` | `data[].attributes.instance` (trùng `meta.instance`) | Chính là machine id (14 hex). |
| `region` | `data[].attributes.region` (trùng `meta.region`) | |
| `provider` | `data[].attributes.meta.event.provider` | Đã thấy: `app`, `runner`, `health`, `proxy`. |
| `process_group` | **không có** | Phải lấy qua Machines API (dưới). |

`meta.http`, `meta.error`, `meta.url` đều `null` trên cả 875 dòng.

Số dòng theo provider/level trong 875 dòng (10:53 → 12:40 UTC): `app/info` 793, `runner/info` 61,
`health/error` 7, `health/info` 7, `health/warn` 2, `proxy/info` 5.

## Phân trang và backlog

- `next_token` là timestamp (ns từ epoch) của dòng cuối trang. Gọi với token trả các dòng có
  timestamp **lớn hơn hẳn** token (token bằng đúng timestamp dòng 5 → trang bắt đầu từ dòng 6).
- Trang tối đa **100 dòng**, sắp tăng dần theo thời gian.
- Không có dòng mới: `data: []` và `meta.next_token == ""`. **Puller phải giữ cursor cũ** khi gặp
  chuỗi rỗng, không được ghi đè.
- Gọi lần đầu không có token: trả **100 dòng mới nhất** (đuôi log), không phải một khoảng thời gian.
  Hôm nay 100 dòng đó dài khoảng 14 phút.
- `next_token=0` và `next_token=garbage` cũng trả 100 dòng mới nhất với HTTP 200, không báo lỗi.
- Token cũ (1 giờ, 6 giờ, 24 giờ, 30 ngày trước) chạy được và đi tiếp theo chuỗi. Dòng cũ nhất có
  được là 10:53:34 hôm nay, tức là dòng đầu tiên của app (app mới tạo). Thời gian lưu giữ chưa đo được.
- Mỗi lần gọi trả tối đa 100 dòng, nên nếu hơn 100 dòng đến trong một chu kỳ 5 giây thì cần gọi
  tiếp trong cùng chu kỳ cho tới khi trang ít hơn 100 dòng.

## Process group: dùng Machines API

`GET https://api.machines.dev/v1/apps/<app>/machines` trả mảng machine. `[].id` là machine id,
trùng với `attributes.instance` của dòng log. `[].config.metadata.fly_process_group` có mặt trên
mọi machine đang chạy:

| machine id | `fly_process_group` |
|---|---|
| `080d700f256418` | `app` |
| `8d99044fe72d18` | `worker` |

Machine tạm của `release_command` (ví dụ `e820794ce74518`, `48ee745ad745d8`) và machine của các
lần deploy cũ sẽ không còn trong danh sách sau khi bị huỷ, nên `process_group` của chúng là `None`
(`service = "ai-trip-api/unknown"`). Dòng `proxy` autostop có chuỗi `process group=app` nhưng không
nên dựa vào đó.

## Chuỗi message của nền tảng

**Lưu ý cho parser (Task 7):** các dòng của init Fly (exit, signal, OOM) đến với
`provider == "app"` và có mã ANSI phía trước, không phải `runner`. Regex nhận dạng nền tảng phải
chạy trên mọi dòng không phải JSON (dùng `re.search`, không dùng `match`), không chỉ dòng
`provider != "app"`.

### Đã thấy trên `ai-trip-api`

| Sự kiện | provider / level | Chuỗi |
|---|---|---|
| Process thoát (kèm code) | `app` / `info` | `\u001b[32m INFO\u001b[0m Main child exited normally with code: 0` (12 lần), `... code: 1` (1 lần, migration lỗi xác thực DB). "normally" xuất hiện cả khi code khác 0. |
| Dừng có kế hoạch (deploy, autostop, restart) | `app` / `info` | `\u001b[32m INFO\u001b[0m Sending signal SIGINT to main child process w/ PID 594`, rồi `Main child exited normally with code: 0`, `Starting clean up.`, `[ 2948.887889] reboot: Restarting system` |
| Không restart theo policy | `runner` / `info` | `machine restart policy set to 'no', not restarting` (machine của `release_command`) |
| Máy khởi động | `runner` / `info` | `Machine created and started in 3.607s`, `Machine started in 488ms`, `Pulling container image registry.fly.io/<app>@sha256:<digest>`, `Configuring firecracker` |
| Health check thất bại | `health` / `error` | `Health check 'servicecheck-00-http-8000' on port 8000 has failed. Your app is not responding properly. Services exposed on ports [80, 443] will have intermittent failures until the health check passes.` |
| Health check cảnh báo | `health` / `warn` | `Health check 'servicecheck-00-http-8000' on port 8000 is in a 'warning' state. Your app may not be responding properly. Services exposed on ports [80, 443] may have intermittent failures until the health check passes.` |
| Health check hồi phục | `health` / `info` | `Health check 'servicecheck-00-http-8000' on port 8000 is now passing.` |
| Autostop / autostart | `proxy` / `info` | `App ai-trip-api has excess capacity, autostopping machine 080d700f256418. 1 out of 2 machines left running (region=sin, process group=app)`, `Starting machine`, `machine started in 721.042931ms`, `machine became reachable in 5.171092342s` |

Exit code 130/143 chưa thấy: worker và uvicorn bắt SIGINT rồi thoát với code 0.

**Health check thất bại xảy ra ở mọi lần khởi động** (failed lúc 12:21:46, passing lúc 12:21:51),
vì check chạy trước khi uvicorn sẵn sàng. Nếu mỗi dòng `has failed` đều thành `CRITICAL` thì mỗi
lần deploy hay autostart sẽ có cảnh báo giả. Task 7/6 cần cân nhắc: chỉ báo khi không có
`is now passing` trên cùng instance trong khoảng N giây, hoặc hạ xuống `WARNING`.

### Chưa kiểm chứng (không tái hiện được bằng token chỉ đọc)

| Sự kiện | Chuỗi | Nguồn |
|---|---|---|
| OOM (kernel, provider `app`) | `Out of memory: Killed process 318 (beam.smp) total-vm:1789260kB, anon-rss:83092kB, file-rss:0kB, shmem-rss:71476kB, UID:65534 pgtables:472kB oom_score_adj:0` | https://community.fly.io/t/simple-phoenix-app-with-shared-cpu-1x-is-failing-with-oom/21164 |
| OOM (init, provider `app`) | `INFO Main child exited with signal (with signal 'SIGKILL', core dumped? false)` rồi `INFO Process appears to have been OOM killed!` | như trên |
| Hết số lần restart (provider `runner`) | `machine has reached its max restart count (10)` (cũng gặp dạng `... max restart count of 10`) | https://community.fly.io/t/fly-io-shopify-app-stops-working-all-of-a-sudden/17988, https://community.fly.io/t/whats-the-proper-way-to-deploy-again-after-reaching-max-restart-count/23956 |
| Thoát và không restart (provider `runner`) | `machine exited with exit code 0, not restarting` | https://community.fly.io/t/error-after-fly-deploy/19313 |
| Không có policy (provider `runner`) | `machine did not have a restart policy, defaulting to restart` | như trên |
| VM chết bất thường (provider `app`, level `warn`) | `Virtual machine exited abruptly` | như trên |

Regex gợi ý (khớp cả hai nguồn trên):

- exit: `Main child exited normally with code: (\d+)` và `machine exited with exit code (\d+)`
- OOM: `Out of memory: Killed process|Process appears to have been OOM killed`
- hết restart: `max restart count`
- health check: `Health check .* has failed`

## Fixture

- `tests/fixtures/fly/logs_page_platform.json`: trang thật đầu tiên của app (10:53 → 11:01): runner
  kéo image, traceback migration tách thành từng dòng, `Main child exited normally with code: 1`,
  `machine restart policy set to 'no', not restarting`, health warn/error/passing, các lần SIGINT.
  Không có dòng OOM hay max restart (xem phần chưa kiểm chứng).
- `tests/fixtures/fly/logs_page_app.json`: trang thật thứ tư (11:17 → 11:28): request API, `WARNING`
  của model router, autostart của proxy.
- Đã xoá trước khi lưu: IPv4 → `<ipv4>`, IPv6 6PN `fdaa:...` → `<ipv6>`, UUID của user/conversation
  → `00000000-0000-0000-0000-000000000000`, phần hex định danh trong `id` → giá trị giả. Toạ độ đã
  được app che sẵn (`lat=*`). Không có token, email hay nội dung chat.
- `tests/fixtures/fly/nats_event_sample.json`: tự viết theo format NATS (dưới), message lấy từ dòng thật.

Log app hiện là text (`HH:MM:SS | logger | LEVEL | msg`), traceback bị tách mỗi dòng thành một
dòng log. Task 13 chuyển sang JSON một dòng thì `exc` mới đi nguyên khối.

## Format push (NATS / Vector), để dùng sau

`fly-log-shipper` (https://github.com/superfly/fly-log-shipper) chạy Vector, subscribe NATS (`nats://[${NETWORK-fdaa}::3]:4223`, chưa kiểm chứng địa chỉ chính xác),
user = org slug (`ORG`), password = token (`ACCESS_TOKEN`). Subject
`logs.<app_name>.<region>.<instance_id>`, mặc định `logs.>`. Sink HTTP dùng `HTTP_URL` + `HTTP_TOKEN`
(Bearer). Shipper parse `message` của NATS thành event (`. = parse_json!(.message)`), sink HTTP gửi
mảng JSON các event.

Hình dạng event, lấy từ struct `natsLog` trong flyctl
(https://github.com/superfly/flyctl/blob/master/logs/entry.go):

```json
{
  "event": {"provider": "app"},
  "fly": {"app": {"instance": "080d700f256418", "name": "ai-trip-api"}, "region": "sin"},
  "host": "0000",
  "log": {"level": "info"},
  "message": "...",
  "timestamp": "2026-11-30T11:19:18.771811512Z"
}
```

flyctl map sang dạng của API log: `instance ← fly.app.instance`, `level ← log.level`,
`message ← message`, `region ← fly.region`, `timestamp ← timestamp`,
`meta.event.provider ← event.provider`. Event NATS **không có `id`**, nên `FlyPushParser` cần tự
sinh `source_id` (ví dụ `f"{instance}-{timestamp}"` hoặc hash của event). Event cũng không có process
group. Hình dạng này chưa kiểm chứng bằng shipper thật.

## Quyết định (Task 1, Step 5)

- API log dùng được: Task 7 dùng HTTP API theo đúng các trường trên, không chuyển sang
  `fly logs --json` subprocess.
- Log không có process group: Task 7 viết `FlyMachinesClient.process_groups` (Machines API,
  `config.metadata.fly_process_group`, map theo machine id = `instance`, cache 10 phút).
- Điều chỉnh so với Interfaces của Task 7, rút ra từ dữ liệu thật:
  1. Header là `Authorization: <token nguyên văn>` (token đã có `FlyV1 `), không thêm `Bearer`.
  2. `meta.next_token == ""` khi trang rỗng: giữ cursor cũ.
  3. Regex nền tảng chạy trên cả dòng `provider == "app"` (exit/OOM của init Fly đến dưới `app`, có mã ANSI).
  4. Với `provider == "app"`, bỏ qua `attributes.level` (luôn `info`) và dò từ khoá trong message.
  5. Health check `has failed` xuất hiện ở mọi lần khởi động rồi `is now passing` sau vài giây: cần
     chống cảnh báo giả (xem phần health check ở trên).
