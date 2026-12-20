FROM python:3.12-alpine
RUN apk add --no-cache ffmpeg && pip install --no-cache-dir aiohttp==3.11.*
COPY proxy.py /proxy.py
USER 1000
CMD ["python3", "-u", "/proxy.py"]
