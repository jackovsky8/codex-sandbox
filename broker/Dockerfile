FROM python:3.12-slim
RUN pip install --no-cache-dir docker==7.1.0
COPY server.py /app/server.py
ENV PYTHONDONTWRITEBYTECODE=1
CMD ["python", "/app/server.py"]
