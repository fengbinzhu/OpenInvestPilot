FROM python:3.12-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /app
COPY backend ./backend
COPY scripts/seed_official.py ./scripts/
COPY index.html .
RUN python -m pip install --no-cache-dir -e ./backend && useradd -m pilot && mkdir /strategies /cache && chown pilot /strategies /cache
USER pilot
CMD ["python","-m","uvicorn","oip.app:app","--host","0.0.0.0","--port","8000"]
