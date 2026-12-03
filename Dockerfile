# Imagen del Core Banking (se publica en Amazon ECR y corre en Amazon EKS)
FROM python:3.12-slim
WORKDIR /app
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 ERP_DB=/data/erp_bancario.db
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY src ./src
RUN mkdir -p /data && useradd -m erp && chown erp /data
USER erp
EXPOSE 8000
HEALTHCHECK CMD python -c "import urllib.request; urllib.request.urlopen('http://localhost:8000/salud')"
CMD ["uvicorn", "erp.main:api", "--app-dir", "src", "--host", "0.0.0.0", "--port", "8000"]
