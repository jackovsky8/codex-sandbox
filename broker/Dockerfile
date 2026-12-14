FROM docker:28-cli AS client
RUN cp "$(find /usr/local /usr/libexec -name docker-compose -type f 2> /dev/null | head -1)" /compose-plugin
FROM python:3.12-slim
COPY --from=client /usr/local/bin/docker /usr/local/bin/docker
COPY --from=client /compose-plugin /usr/local/libexec/docker/cli-plugins/docker-compose
RUN pip install --no-cache-dir docker==7.1.0
COPY server.py policy.py approvals.py engine.py gateway.py browser.py fixtures.py /app/
ENV PYTHONDONTWRITEBYTECODE=1
CMD ["python", "/app/server.py"]
