FROM python:3.13-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

WORKDIR /app

RUN addgroup --system forwarder && adduser --system --ingroup forwarder forwarder

COPY src/ /app/src/

USER forwarder

EXPOSE 10560/tcp

CMD ["python", "/app/src/fmc003_forwarder.py"]
