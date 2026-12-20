FROM python:3.12-slim
WORKDIR /app
COPY mail_server.py .
USER 1000:1000
ENV PYTHONUNBUFFERED=1 PORT=8093 MAIL_DATA=/data TZ=Europe/Berlin
CMD ["python", "mail_server.py"]
