# CPython 3.13, Linux x86_64. The native modules require glibc through 2.34.
FROM python:3.13-slim-trixie
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_DISABLE_PIP_VERSION_CHECK=1 \
    OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 MKL_NUM_THREADS=1 RAYON_NUM_THREADS=2 \
    TZ=Asia/Shanghai
WORKDIR /app
COPY backend/pyproject.toml backend/
RUN apt-get update && apt-get install -y --no-install-recommends libgcc-s1 libseccomp2 tzdata \
    && rm -rf /var/lib/apt/lists/* \
    && python -c "import tomllib; print('\n'.join(tomllib.load(open('backend/pyproject.toml','rb'))['project']['dependencies']))" > /tmp/runtime.txt \
    && python -m pip install --no-cache-dir -r /tmp/runtime.txt
COPY backend ./backend
COPY scripts ./scripts
COPY index.html .
COPY web ./web
RUN python -m pip install --no-cache-dir --no-deps -e ./backend \
    && useradd -m -u 10001 pilot \
    && chmod -R a+rX /app \
    && install -d -o pilot -g pilot /strategies /cache /inbox /outbox /logs /backups /charts
ARG OIP_SHA=unknown
ENV OIP_SHA=$OIP_SHA
USER pilot
CMD ["python","-m","uvicorn","oip.app:app","--host","127.0.0.1","--port","8000"]
