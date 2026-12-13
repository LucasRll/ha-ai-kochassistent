FROM python:3.13-alpine

RUN apk add --no-cache ca-certificates tzdata

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    DATA_DIR=/data \
    PORT=8099

WORKDIR /app
COPY app/ /app/

CMD ["python3", "-u", "/app/server.py"]
