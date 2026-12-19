FROM python:3.12-slim

WORKDIR /app
COPY pyproject.toml README.md ./
COPY discord_muse_bridge ./discord_muse_bridge
RUN pip install --no-cache-dir .

ENV BRIDGE_DATA_DIR=/app/data
VOLUME ["/app/data"]
CMD ["discord-muse-bridge-bot"]
