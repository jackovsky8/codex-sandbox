"""Validate the selection on the host. Send one private record over pinned SSH."""

import getpass
import http.client
import json
from pathlib import Path
import subprocess
import sys
import warnings

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from proxy import rules  # noqa: E402


def fetch(token, path):
    conn = http.client.HTTPSConnection("api.github.com", timeout=15)
    try:
        conn.request(
            "GET",
            path,
            headers={"Authorization": "Bearer " + token, "User-Agent": "sandbox-enrollment"},
        )
        response = conn.getresponse()
        if response.status != 200:
            raise SystemExit(
                f"GitHub validation failed (HTTP {response.status}). Check token access and expiry."
            )
        return json.load(response)
    finally:
        conn.close()


def review(record):
    token, repos = rules.selection(record)
    private = set()
    for page in range(1, 102):
        rows = fetch(token, f"/user/repos?visibility=private&per_page=100&page={page}")
        if not isinstance(rows, list):
            raise ValueError
        private.update(rules.repository(row["full_name"]) for row in rows)
        if len(rows) < 100:
            break
    else:
        raise SystemExit("Cannot verify the full private repository list.")
    print("Private repositories reported by GitHub")
    print("\n".join(sorted(private)) or "(none)")
    if private - set(repos):
        raise SystemExit(
            "Token sees additional private repositories. Narrow its selection on GitHub."
        )
    for repo in repos:
        if rules.repository(fetch(token, "/repos/" + repo)["full_name"]) != repo:
            raise SystemExit("Repository name mismatch.")
    print("Proxy allowlist")
    print("\n".join(repos))


def main(command):
    print(
        "Create a fine-grained token with Only select repositories. GitHub does not expose that setting here."
    )
    names = input("Allowed OWNER/REPO names, separated by commas: ")
    repos = sorted({rules.repository(name.strip()) for name in names.split(",")})
    with warnings.catch_warnings():
        warnings.simplefilter("error", getpass.GetPassWarning)
        token = getpass.getpass("Fine-grained GitHub token (hidden): ")
    record = {"token": token, "repositories": repos}
    review(record)
    if input("Type APPROVE to replace GitHub access: ") != "APPROVE":
        raise SystemExit("Cancelled.")
    raise SystemExit(subprocess.run(command, input=json.dumps(record).encode()).returncode)


if __name__ == "__main__":
    try:
        main(sys.argv[1:])
    except (Exception, KeyboardInterrupt):
        sys.exit(
            "GitHub enrollment failed. Check repository names, fine-grained token and connectivity."
        )
