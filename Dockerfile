# Image dasar minimal
FROM python:3.13-slim

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1

# Folder kerja di dalam container
WORKDIR /app

# Install dependency lebih dulu agar cache build terpakai
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# Salin source code (milik root, tidak bisa diubah oleh user aplikasi)
COPY app.py .
COPY templates/ templates/
COPY static/ static/

# User non-root; hanya folder data yang boleh ditulis
RUN useradd --uid 10001 --no-create-home --shell /usr/sbin/nologin appuser \
    && mkdir data && chown appuser:appuser data
USER appuser

EXPOSE 5000

HEALTHCHECK --interval=30s --timeout=3s CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:5000/login')"

CMD ["gunicorn", "--bind", "0.0.0.0:5000", "--workers", "1", "--threads", "4", "--no-control-socket", "--access-logfile", "-", "app:app"]
