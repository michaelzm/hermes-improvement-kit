FROM python:3.12-slim
RUN pip install --no-cache-dir numpy==2.3.5
WORKDIR /app
COPY recall_server.py .
USER 1000:1000
ENV PYTHONUNBUFFERED=1 PORT=8092 RECALL_DB=/data/recall.sqlite3 TZ=Europe/Berlin
CMD ["python", "recall_server.py"]
