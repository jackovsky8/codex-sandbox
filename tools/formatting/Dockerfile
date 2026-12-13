FROM golang:1.25-bookworm@sha256:3b4a11519ad929d1e1d261a12cff056f0c85b735253d7d861346b9c6f8b36437 AS go
ENV CGO_ENABLED=0 GOTOOLCHAIN=go1.26.3
RUN go install mvdan.cc/sh/v3/cmd/shfmt@v3.12.0
RUN go install github.com/reteps/dockerfmt@v1.0.0

FROM node:22-bookworm-slim@sha256:bb1bfa8eeb0ecbb463fc52f1b689d147b73f53cc57ab6cf0d22eb27504e27070 AS node
WORKDIR /tools
COPY package*.json ./
RUN npm ci --ignore-scripts --no-audit --no-fund

FROM python:3.12-slim@sha256:5b5fe805d367f8f5a359ded6ab2652b7f9a206453ee6ee789c0045ba6ec15016
COPY requirements.txt /tools/
RUN pip install --no-cache-dir --require-hashes -r /tools/requirements.txt
COPY --from=go /go/bin/ /usr/local/bin/
COPY --from=node /usr/local/bin/node /usr/local/bin/
COPY --from=node /usr/lib/x86_64-linux-gnu/libstdc++.so.6 /usr/lib/x86_64-linux-gnu/
COPY --from=node /tools/ /tools/
ENV PATH="/tools/node_modules/.bin:${PATH}" HOME=/tmp
RUN ln -s /tools/node_modules /node_modules
RUN prettier --version && test -x /tools/node_modules/.bin/taplo && test -x /usr/local/bin/dockerfmt && shfmt --version
USER 10001:10001
WORKDIR /tmp
ENTRYPOINT ["python", "-I", "-B", "/tools/worker.py"]
COPY worker.py /tools/
