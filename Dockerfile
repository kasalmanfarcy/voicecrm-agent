FROM python:3.12-slim-bookworm
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PLAYWRIGHT_BROWSERS_PATH=/opt/browsers PORT=8080
WORKDIR /srv
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
RUN apt-get update && apt-get install -y --no-install-recommends libatomic1 \
    && python -m playwright install --with-deps --only-shell chromium \
    && chmod -R a+rX /opt/browsers \
    && useradd --create-home --uid 10001 viewer
COPY app/ app/
COPY frontend/ frontend/
USER viewer
EXPOSE 8080
HEALTHCHECK --interval=30s --timeout=4s --start-period=20s CMD python -c "import os,urllib.request; urllib.request.urlopen('http://127.0.0.1:'+os.environ['PORT']+'/healthz', timeout=3)"
CMD ["sh","-c","exec python -m uvicorn app.main:app --host 0.0.0.0 --port \"$PORT\" --workers 1 --ws-max-size 4096 --no-access-log"]
