#!/usr/bin/env python3
"""Use repository REST routes for commands that normally require global GraphQL."""

import argparse
import os
from pathlib import Path
import re
import subprocess
import sys


def git(*args):
    return subprocess.check_output(["git", *args], text=True).strip()


def api(repo, *args):
    return subprocess.check_output(
        ["/usr/bin/gh", "api", "--hostname", "github.com", "repos/" + repo, *args], text=True
    ).strip()


def main(args):
    if not Path("/trust/github-enabled").exists():
        os.execv("/usr/bin/gh", ["gh", *args])
    os.environ["GH_TOKEN"] = "proxy-placeholder"
    os.environ["GH_HOST"] = "github.com"
    if args[:2] not in (["repo", "clone"], ["pr", "list"], ["pr", "create"]):
        os.execv("/usr/bin/gh", ["gh", *args])
    parser = argparse.ArgumentParser(prog="gh " + " ".join(args[:2]), allow_abbrev=False)
    if args[0] == "repo":
        parser.add_argument("repo")
        parser.add_argument("directory", nargs="?")
    else:
        parser.add_argument("-R", "--repo")
        if args[1] == "list":
            parser.add_argument("-s", "--state", choices=["open", "closed", "all"], default="open")
        else:
            parser.add_argument("-B", "--base")
            parser.add_argument("-H", "--head")
            parser.add_argument("-t", "--title")
            parser.add_argument("-b", "--body", default="")
            parser.add_argument("-d", "--draft", action="store_true")
    opts = parser.parse_args(args[2:])
    repo = opts.repo or os.environ.get("GH_REPO") or git("remote", "get-url", "origin")
    repo = repo.removeprefix("https://github.com/").removesuffix("/").removesuffix(".git")
    if not re.fullmatch(r"[a-zA-Z0-9-]+/[a-zA-Z0-9_.-]+", repo) or repo.split("/")[1] in (
        ".",
        "..",
    ):
        sys.exit("Specify a GitHub OWNER/REPO.")
    if args[0] == "repo":
        os.execvp(
            "git",
            [
                "git",
                "clone",
                "--",
                "https://github.com/" + repo + ".git",
                *([opts.directory] if opts.directory else []),
            ],
        )
    if args[1] == "list":
        print(
            api(
                repo + "/pulls?state=" + opts.state,
                "--jq",
                ".[] | [.number,.title,.head.ref,.html_url] | @tsv",
            )
        )
    else:
        base = opts.base or api(repo, "--jq", ".default_branch")
        head = opts.head or git("branch", "--show-current")
        title = opts.title or input("Pull request title: ").strip()
        if not title or not head:
            sys.exit("Specify a title and an already pushed branch.")
        print(
            api(
                repo + "/pulls",
                "-X",
                "POST",
                "-f",
                "base=" + base,
                "-f",
                "head=" + head,
                "-f",
                "title=" + title,
                "-f",
                "body=" + opts.body,
                "-F",
                "draft=" + str(opts.draft).lower(),
                "--jq",
                ".html_url",
            )
        )


if __name__ == "__main__":
    try:
        main(sys.argv[1:])
    except subprocess.CalledProcessError as error:
        sys.exit(error.returncode)
