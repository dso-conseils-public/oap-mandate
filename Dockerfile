FROM node:24.24.0-slim AS frontend-builder

WORKDIR /srv/frontend
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci
COPY frontend/ ./
RUN npm run build

FROM python:3.11-slim AS builder

RUN python -m venv /opt/venv
ENV PATH="/opt/venv/bin:${PATH}"
COPY requirements.txt /tmp/requirements.txt
RUN pip install --no-cache-dir -r /tmp/requirements.txt

FROM python:3.11-slim

RUN groupadd --system --gid 10001 app \
    && useradd --system --uid 10001 --gid 10001 --no-create-home --shell /usr/sbin/nologin app
ENV PATH="/opt/venv/bin:${PATH}" \
    PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1
WORKDIR /srv/oap-mandate
COPY --from=builder /opt/venv /opt/venv
COPY instance.py ./
COPY config/settings.yaml ./config/settings.yaml
COPY instance/ ./instance/
COPY --from=frontend-builder /srv/frontend/dist/frontend/browser/ ./frontend/dist/frontend/browser/
USER 10001:10001
EXPOSE 3000
CMD ["python", "instance.py"]
