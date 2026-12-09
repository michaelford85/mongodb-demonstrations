FROM python:3.12-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /app
# build context is the demo root (see scripts/build_images.sh)
COPY loadtest/requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY loadtest/locustfile.py .
# Headless: no web UI, results go straight to Atlas.
CMD ["python", "locustfile.py"]
