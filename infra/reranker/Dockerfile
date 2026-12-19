FROM python:3.12-slim-bookworm

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    FASTEMBED_CACHE_PATH=/cache \
    HF_ENDPOINT=https://hf-mirror.com

WORKDIR /app
RUN pip install --no-cache-dir -i https://pypi.tuna.tsinghua.edu.cn/simple fastapi==0.115.12 uvicorn==0.34.0 fastembed==0.7.1

COPY app.py /app/app.py
RUN mkdir -p /cache

EXPOSE 8080
CMD ["uvicorn", "app:app", "--host", "0.0.0.0", "--port", "8080"]
