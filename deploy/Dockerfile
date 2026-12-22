FROM python:3.12.10-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_DISABLE_PIP_VERSION_CHECK=1
WORKDIR /app
COPY backend/pyproject.toml backend/
RUN python -c "import tomllib; print('\n'.join(tomllib.load(open('backend/pyproject.toml','rb'))['project']['dependencies']))" > /tmp/runtime.txt && pip install --no-cache-dir -r /tmp/runtime.txt
COPY backend ./backend
COPY scripts ./scripts
COPY index.html .
COPY web ./web
RUN python -m pip install --no-deps -e ./backend && useradd -m -u 10001 pilot && mkdir /strategies /cache /inbox /outbox /logs && chown pilot:pilot /strategies /cache /inbox /outbox /logs
ARG OIP_SHA=unknown
ENV OIP_SHA=$OIP_SHA
USER pilot
CMD ["python","-m","uvicorn","oip.app:app","--host","0.0.0.0","--port","8000"]
