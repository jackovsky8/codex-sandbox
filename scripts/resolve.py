import json, subprocess, pathlib

root = pathlib.Path(__file__).resolve().parents[1]
cat = json.loads((root / "config/catalog.json").read_text())
result = {}
for name, image in cat.items():
    subprocess.run(["docker", "pull", image], check=True)
    digests = json.loads(
        subprocess.check_output(
            ["docker", "image", "inspect", "--format", "{{json .RepoDigests}}", image], text=True
        )
    )
    # Docker canonicalizes docker.io/library names; match repository suffix.
    repo = image.rsplit(":", 1)[0].removeprefix("docker.io/").removeprefix("library/")
    choices = [
        d
        for d in digests
        if d.split("@")[0].removeprefix("docker.io/").removeprefix("library/") == repo
    ]
    if len(choices) != 1:
        raise RuntimeError(f"Ambiguous digest: {image}: {digests}")
    result[name] = choices[0]
(root / "config/candidates.json").write_text(json.dumps(result, indent=2) + "\n")
print(json.dumps(result, indent=2))
