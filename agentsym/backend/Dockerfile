FROM python:3.13-slim

WORKDIR /app

# Install dependencies first for better layer caching.
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY . .

EXPOSE 8000

# DATABASE_URL (optional) selects Postgres; otherwise local SQLite is used.
# Honors $PORT for hosts that inject it (Render/Railway/Fly), defaulting to 8000.
CMD ["sh", "-c", "uvicorn app:app --host 0.0.0.0 --port ${PORT:-8000}"]
