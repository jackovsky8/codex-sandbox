FROM ubuntu:24.04 AS enrollment
RUN apt-get update && DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends python3 python3-cryptography ca-certificates ca-certificates-java openjdk-21-jre-headless && rm -rf /var/lib/apt/lists/*
RUN install -d -o 10001 -g 10001 -m 700 /signer /rules && install -d -o 10001 -g 10001 -m 755 /trust
COPY admin.py rules.py /app/
USER 10001:10001
ENTRYPOINT ["python3", "-B", "/app/admin.py"]
CMD ["init"]

FROM python:3.12-slim AS proxy
RUN pip install --no-cache-dir h11==0.16.0 tldextract==5.3.0
RUN install -d -o 10001 -g 10001 -m 700 /rules /network
COPY server.py rules.py https.py network.py /app/
ENV PYTHONDONTWRITEBYTECODE=1
CMD ["python", "/app/server.py"]
