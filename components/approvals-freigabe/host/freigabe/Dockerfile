FROM python:3.12-alpine
WORKDIR /app
COPY freigabe.py capabilities.json browser-policy-locked.json /app/
USER 1000
CMD ["python3", "-u", "/app/freigabe.py"]
