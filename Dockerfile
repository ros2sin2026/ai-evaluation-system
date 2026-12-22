FROM python:3.12-slim
RUN useradd --system --create-home appuser && mkdir /data && chown appuser /data
WORKDIR /app
COPY app/ ./
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 HOST=0.0.0.0 PORT=8000 MVP_DB=/data/support.sqlite3
USER appuser
EXPOSE 8000
HEALTHCHECK CMD python -c "from urllib.request import urlopen; urlopen('http://127.0.0.1:8000/healthz',timeout=3)"
CMD ["python","mvp.py"]
