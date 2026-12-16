# VERBA для врачей: формуляр БАД + ассистент врача
FROM python:3.13-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /srv
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY app ./app
COPY data ./data
RUN useradd -u 10001 -M verba
USER 10001
EXPOSE 8080
HEALTHCHECK CMD python -c "import urllib.request;urllib.request.urlopen('http://127.0.0.1:8080/healthz')"
# X-Forwarded-For/Proto разбирает uvicorn; список доверенных адресов задаёт FORWARDED_ALLOW_IPS
# в deployment.yaml (по умолчанию uvicorn доверяет только loopback).
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8080"]
