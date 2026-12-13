#!/usr/bin/env bash
set -euo pipefail
run() { docker compose exec -T codex "$@"; }
run test -r /workspace/.agents/skills/sandbox-toolchains/SKILL.md
run python3 -c 'import yaml'
run /opt/python313/bin/python -c 'import yaml'
run node -e 'require("assert").strictEqual(process.version,"v22.22.3")'
run python3 - <<'PY'
import pathlib, subprocess, tempfile
with tempfile.TemporaryDirectory() as directory:
    helper = pathlib.Path(directory) / "probe"
    helper.write_text("#!/bin/sh\nexit 0\n")
    helper.chmod(0o700)
    subprocess.run([helper], check=True)
PY
run bash -c '
    source /opt/toolchains-init.sh
    sdk use java 17-local &&
        sdk use maven 3.8.7-local &&
        sdk use gradle 9.2.1 &&
        nvm use 24.15.0 &&
        [[ $(node -v) == v24.15.0 ]] &&
        [[ $(java -version 2>&1) == *"version \"17."* ]] &&
        [[ $(mvn --version) == *"Apache Maven 3.8.7"* ]] &&
        [[ $(gradle --version) == *"Gradle 9.2.1"* ]]
'
run gh --version
run gh pr create --help >/dev/null
run python3 -c 'import os; assert os.getuid()==1000; assert not os.path.exists("/var/run/docker.sock")'
run python3 - <<'PY'
import errno, os
try:
    os.close(os.open("/etc/codex-security-test", os.O_CREAT | os.O_EXCL | os.O_WRONLY))
except OSError as exc:
    if exc.errno != errno.EROFS:
        raise
else:
    raise SystemExit("Root filesystem writable")
PY
run servicectl list | jq -e '.services | type == "array"' >/dev/null
run python3 - <<'PY'
import urllib.request,urllib.error,socket
for path,body,method,expected in [('/containers/unknown',None,'POST',404),('/containers/postgres',b'{"privileged":true}','POST',400),('/containers/postgres/logs',None,'DELETE',405)]:
    try: urllib.request.urlopen(urllib.request.Request('http://broker:8080'+path,data=body,method=method),timeout=10); raise AssertionError(path)
    except urllib.error.HTTPError as e: assert e.code==expected,(path,e.code)
with urllib.request.urlopen("http://broker:2375/_ping",timeout=10) as response:
    assert response.read()==b"OK"
for path,body in [("/containers/create",b'{"Image":"redis:7-bookworm","HostConfig":{"Privileged":true}}'),("/build",b'{}'),("/containers/prune",b'{}'),("/approve",b'{}')]:
    try: urllib.request.urlopen("http://broker:2375"+path,data=body,timeout=10); raise AssertionError(path)
    except urllib.error.HTTPError as e: assert e.code==403,(path,e.code)
for target in [('1.1.1.1',443),('169.254.169.254',80)]:
    try: s=socket.create_connection(target,timeout=3); s.close(); raise AssertionError(target)
    except OSError: pass
PY
run python3 - <<'PY'
import http.client
connection = http.client.HTTPConnection("proxy", 3128, timeout=10)
connection.request("CONNECT", "denied.invalid:443")
status = connection.getresponse().status
if status != 403:
    raise SystemExit(f"Expected proxy denial, got HTTP {status}")
PY
run python3 -c 'import urllib.request,urllib.error
try: urllib.request.urlopen("https://chatgpt.com/",timeout=30).close()
except urllib.error.HTTPError: pass'
for service in codex broker proxy; do
    docker inspect "$(docker compose ps -q "$service")" | python3 -c '
import json,sys
item=json.load(sys.stdin)[0]
private={m["Destination"]:m["RW"] for m in item["Mounts"] if m["Destination"] in ("/trust","/signer","/rules")}
assert private=={"codex":{"/trust":False},"proxy":{"/rules":False},"broker":{}}[sys.argv[1]]
assert not item["HostConfig"]["PortBindings"]
mounts=[m for m in item["Mounts"] if m["Destination"]=="/var/run/docker.sock"]
assert len(mounts)==int(sys.argv[1]=="broker")
if sys.argv[1]=="codex":
    assert not any(m["Type"]=="bind" for m in item["Mounts"])
' "$service"
done
echo 'Security smoke tests passed'
