FROM python:3.11-slim
ARG SERVICE_NAME=gateway
ENV SERVICE_NAME=$SERVICE_NAME \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    HOST=0.0.0.0 \
    PORT=8080 \
    DATA_DIR=/data
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt \
    && useradd --uid 10001 --create-home app
COPY common ./common
COPY services/__init__.py ./services/__init__.py
COPY services/${SERVICE_NAME} ./services/${SERVICE_NAME}
COPY service.py .
RUN mkdir -p /data && chown -R app:app /app /data
USER app
EXPOSE 8080
HEALTHCHECK --interval=15s --timeout=4s --start-period=15s --retries=3 CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8080/health',timeout=3)"
CMD ["sh", "-c", "exec python service.py \"$SERVICE_NAME\""]
