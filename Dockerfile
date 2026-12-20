FROM python:3.11-slim

WORKDIR /app
COPY requirements.txt ./
RUN python -m pip install --no-cache-dir -r requirements.txt
COPY web_app.py database.py forecasting.py ai_engine.py ./
COPY frontend/ ./frontend/
COPY scripts/ ./scripts/

ENV AUTH_DB_PATH=/data/auth.sqlite3 \
    RESOURCE_AI_PROFILES_DB=/data/profiles.sqlite3 \
    RESOURCE_AI_OPERATIONS_DB=/data/operations.sqlite3

CMD ["sh", "-c", "python -m uvicorn web_app:app --host 0.0.0.0 --port ${PORT:-8080}"]
