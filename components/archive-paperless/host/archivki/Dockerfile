FROM python:3.12-slim
RUN apt-get update && apt-get install -y --no-install-recommends libgl1 libglib2.0-0 libgomp1 && rm -rf /var/lib/apt/lists/*
# paddlepaddle 3.2.2: 3.3.x fails on CPU with oneDNN ("ConvertPirAttribute2RuntimeAttribute")
RUN pip install --no-cache-dir "paddlepaddle==3.2.2" "paddleocr==3.8.0" pymupdf httpx pillow
ENV PADDLE_PDX_DISABLE_MODEL_SOURCE_CHECK=True PYTHONUNBUFFERED=1
COPY app /app
WORKDIR /app
CMD ["python", "main.py"]
