import contextlib
import io
import unittest
from unittest.mock import patch

from scripts import github_auth
from sandbox import gh


class GitHubTests(unittest.TestCase):
    def test_review(self):
        record = {"token": "github_" + "pat_example", "repositories": ["demo/a"]}
        out = io.StringIO()
        with contextlib.redirect_stdout(out), patch.object(github_auth, "fetch") as fetch:
            fetch.side_effect = [[{"full_name": "demo/b"}]]
            with self.assertRaises(SystemExit):
                github_auth.review(record)
            fetch.side_effect = [[], {"full_name": "Demo/A"}]
            github_auth.review(record)
            fetch.side_effect = [[], {"full_name": "demo/b"}]
            with self.assertRaises(SystemExit):
                github_auth.review(record)
        self.assertNotIn(record["token"], out.getvalue())

    def test_cli(self):
        with (
            patch("pathlib.Path.exists", return_value=True),
            patch.dict("os.environ", {}),
            patch.object(gh, "api", return_value="") as api,
        ):
            gh.main(["pr", "list", "-R", "Demo/A"])
            self.assertEqual(api.call_args.args[0], "Demo/A/pulls?state=open")
            gh.main(["pr", "create", "-R", "Demo/A", "-B", "main", "-H", "test", "-t", "Test"])
            self.assertEqual(api.call_args.args[:3], ("Demo/A/pulls", "-X", "POST"))
