FROM python:3.12-slim
RUN pip install --no-cache-dir onnxruntime==1.26.0 tokenizers==0.22.2 numpy==2.4.4 httpx==0.28.1 httpcore==1.0.9 trafilatura==2.4.0 lxml_html_clean pypdfium2==5.16.0
COPY *.py /app/
USER 1000
CMD ["python","-P","/app/app.py"]
