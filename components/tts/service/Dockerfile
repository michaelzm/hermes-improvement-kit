FROM python:3.12-slim
RUN apt-get update -qq && apt-get install -y -qq --no-install-recommends ffmpeg && rm -rf /var/lib/apt/lists/*
RUN pip install --no-cache-dir --root-user-action=ignore torch --index-url https://download.pytorch.org/whl/cpu \
 && pip install --no-cache-dir --root-user-action=ignore kittenml soundfile
WORKDIR /app
COPY tts_server.py prepare_model.py ./
USER 1000:1000
ENV PYTHONUNBUFFERED=1 HOME=/tmp PORT=8094 MODEL_DIR=/models/kitten-tts-2-mini TZ=Europe/Berlin
CMD ["python", "tts_server.py"]
