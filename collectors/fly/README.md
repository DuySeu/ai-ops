# collectors/fly

**Chưa deploy. Dùng khi ai-ops lên Fly.** Lúc ai-ops chạy local, worker kéo log qua API log của Fly (nguồn pull), không cần collector này.

Collector là một app Fly riêng chạy [fly-log-shipper](https://github.com/superfly/fly-log-shipper) (Vector). Nó đọc luồng log NATS của cả organization và đẩy từng lô sang `POST /ingest/fly` của ai-ops. Mỗi Fly organization cần một collector riêng, với token chỉ đọc và ingest token riêng.

## File

- `Dockerfile`: `FROM flyio/log-shipper:latest`, copy sink vào `/etc/vector/sinks/`.
- `vector/ai-ops-sink.toml`: sink `http` tới `${AIOPS_INGEST_URL}/ingest/fly`, header `Authorization: Bearer ${INGEST_TOKEN}`, codec JSON, lô tối đa 1 MB hoặc 5 giây.
- `fly.toml`: app `ai-ops-collector-<org>`, region `sin`, không mở cổng.

## Deploy (khi cần)

Điều kiện: ai-ops đã chạy trên Fly với URL HTTPS công khai (xem `deploy/fly/fly.toml`).

```bash
cd collectors/fly
# sửa <org> trong fly.toml
fly apps create ai-ops-collector-<org> --org <org>
fly secrets set ORG=<org> ACCESS_TOKEN="$(fly tokens create readonly -o <org>)" \
  AIOPS_INGEST_URL=https://<app ai-ops>.fly.dev INGEST_TOKEN=<token mới>
fly deploy
```

Thêm `<token mới>` vào `INGEST_TOKENS` của ai-ops trước khi deploy collector.

## Chưa kiểm chứng

- Chưa chạy shipper thật lần nào. Hình dạng event NATS lấy từ code của flyctl (xem [docs/sources/fly.md](../../docs/sources/fly.md), mục "Format push"), và `FlyPushParser` được test với `tests/fixtures/fly/nats_event_sample.json` tự viết theo hình dạng đó.
- Tên transform `log_json` và việc sink HTTP với codec `json` gửi cả lô dưới dạng một mảng JSON (`/ingest/fly` chỉ nhận mảng) cần kiểm tra lại với phiên bản log-shipper lúc deploy.
- Event đẩy vào không có process group, nên service trong email là `<app>/unknown`. Nếu cần đúng process group thì `FlyPushParser` phải tra Machines API như puller.
- Log của chính collector và của ai-ops cũng đi qua NATS. Nên lọc chúng ra (ví dụ thêm transform `filter` theo `fly.app.name`) để ai-ops không đọc log của chính nó.
