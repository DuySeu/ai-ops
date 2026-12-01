# Fly log shipper (Vector) with an extra sink that pushes every log line to ai-ops.
# Not deployed yet: ai-ops runs locally and pulls logs instead. See README.md.
FROM flyio/log-shipper:latest

COPY vector/ai-ops-sink.toml /etc/vector/sinks/ai-ops.toml
