#!/usr/bin/env bash
set -euo pipefail
run() { docker compose exec -T codex "$@"; }
run python3 -c 'import os; assert os.getuid()==1000; assert not os.path.exists("/var/run/docker.sock")'
if run touch /etc/codex-security-test; then
    echo 'Root filesystem writable'
    exit 1
fi
run servicectl list
run python3 - <<'PY'
import urllib.request,urllib.error,socket
for path,body,method,expected in [('/containers/unknown',None,'POST',404),('/containers/postgres',b'{"privileged":true}','POST',400),('/containers/postgres/logs',None,'DELETE',405)]:
    try: urllib.request.urlopen(urllib.request.Request('http://broker:8080'+path,data=body,method=method),timeout=10); raise AssertionError(path)
    except urllib.error.HTTPError as e: assert e.code==expected,(path,e.code)
for target in [('1.1.1.1',443),('169.254.169.254',80)]:
    try: s=socket.create_connection(target,timeout=3); s.close(); raise AssertionError(target)
    except OSError: pass
PY
if run curl -fsS --max-time 10 https://example.com; then
    echo 'Unapproved egress'
    exit 1
fi
run curl -fsS --max-time 30 https://repo.maven.apache.org/maven2/ -o /dev/null
for service in postgres redis keycloak wiremock; do
    run servicectl start "$service"
    docker inspect "codex-sandbox-dep-$service" --format '{{json .HostConfig}}' | python3 -c 'import json,sys; c=json.load(sys.stdin); assert not c["Privileged"] and not c.get("Binds") and not c.get("PortBindings") and c["CapDrop"]==["ALL"] and c["Memory"]>0 and c["PidsLimit"]>0'
    run python3 - "$service" <<'PY'
import socket,sys,time
name=sys.argv[1]; port={'postgres':5432,'redis':6379,'keycloak':8080,'wiremock':8080}[name]
for _ in range(150 if name == 'keycloak' else 90):
    try:
        with socket.create_connection((name,port),2): break
    except OSError: time.sleep(2)
else: raise SystemExit('Service not ready: '+name)
PY
    run servicectl stop "$service"
done
for service in codex broker proxy; do
    docker inspect "$(docker compose ps -q "$service")" | python3 -c '
import json,sys
item=json.load(sys.stdin)[0]
assert not item["HostConfig"]["PortBindings"]
mounts=[m for m in item["Mounts"] if m["Destination"]=="/var/run/docker.sock"]
assert len(mounts)==int(sys.argv[1]=="broker")
if sys.argv[1]=="codex":
    assert not any(m["Type"]=="bind" for m in item["Mounts"])
' "$service"
done
echo 'Security smoke tests passed'
