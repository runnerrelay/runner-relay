"""Unit tests for skills/slim-ci/scripts/ci_minutes.py.

The GitHub CLI is mocked; these tests never call the network. Standard library only.
"""

from __future__ import annotations

import importlib.util
import io
import json
import subprocess
import sys
import unittest
from pathlib import Path
from unittest.mock import patch
from urllib.parse import parse_qs, urlparse

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "skills" / "slim-ci" / "scripts" / "ci_minutes.py"


def load_ci_minutes():
    """Load ci_minutes.py as a module.

    Input: none (uses SCRIPT).
    Output: the imported module object.

    Example:
        minutes = load_ci_minutes()
        minutes.when("2026-01-01T00:00:00Z")
    """
    spec = importlib.util.spec_from_file_location("ci_minutes", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def run_payload(run_id: int, name: str, event: str, created: str) -> dict:
    """Build one workflow-run object like the Actions API.

    Input: run_id, name, event, created — fields used by the summarizer.
    Output: a dict with id, name, event and created_at.

    Example:
        run_payload(1, "CI", "push", "2026-01-01T00:00:00Z")
    """
    return {"id": run_id, "name": name, "event": event, "created_at": created}


def query_page(path: str) -> int:
    """Read the page number from a GitHub API path.

    Input: path — API path that may include a query string, for example
    ``repos/o/r/actions/runs?per_page=100&page=2``.
    Output: the integer page, or 1 when the query has no page.

    Example:
        query_page("repos/o/r/actions/runs?per_page=100&page=2")  # 2
    """
    query = parse_qs(urlparse(path).query)
    values = query.get("page", ["1"])
    return int(values[0])


def job_payload(
    name: str,
    created: str,
    started: str | None,
    completed: str | None,
    conclusion: str = "success",
) -> dict:
    """Build one job object like the Actions API.

    Input: name and timestamps; conclusion defaults to success.
    Output: a job dict.

    Example:
        job_payload("unit", "2026-01-01T00:00:00Z", "2026-01-01T00:00:10Z",
                    "2026-01-01T00:01:10Z")
    """
    return {
        "name": name,
        "created_at": created,
        "started_at": started,
        "completed_at": completed,
        "conclusion": conclusion,
    }


class CiMinutesHelpers(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.mod = load_ci_minutes()

    def test_when_parses_zulu_and_empty(self):
        parsed = self.mod.when("2026-01-02T03:04:05Z")
        self.assertEqual(parsed.isoformat(), "2026-01-02T03:04:05+00:00")
        self.assertIsNone(self.mod.when(None))
        self.assertIsNone(self.mod.when(""))

    def test_recent_runs_pages_until_count(self):
        pages = {
            1: {"workflow_runs": [run_payload(i, "CI", "push", "2026-01-01T00:00:00Z") for i in range(1, 101)]},
            2: {"workflow_runs": [run_payload(101, "CI", "push", "2026-01-02T00:00:00Z")]},
        }

        def fake_gh(path: str):
            return pages.get(query_page(path), {"workflow_runs": []})

        with patch.object(self.mod, "gh", side_effect=fake_gh):
            runs = self.mod.recent_runs("owner/repo", 101, None, None)
        self.assertEqual(len(runs), 101)
        self.assertEqual(runs[-1]["id"], 101)

    def test_recent_runs_passes_branch_and_event(self):
        seen = []

        def fake_gh(path: str):
            seen.append(path)
            return {"workflow_runs": []}

        with patch.object(self.mod, "gh", side_effect=fake_gh):
            self.mod.recent_runs("owner/repo", 10, "main", "pull_request")
        self.assertEqual(len(seen), 1)
        self.assertIn("branch=main", seen[0])
        self.assertIn("event=pull_request", seen[0])

    def test_jobs_of_pages_until_short_batch(self):
        def fake_gh(path: str):
            if query_page(path) == 1:
                return {"jobs": [{"name": f"j{i}"} for i in range(100)]}
            return {"jobs": [{"name": "last"}]}

        with patch.object(self.mod, "gh", side_effect=fake_gh):
            jobs = self.mod.jobs_of("owner/repo", 9)
        self.assertEqual(len(jobs), 101)
        self.assertEqual(jobs[-1]["name"], "last")


class CiMinutesMain(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.mod = load_ci_minutes()

    def invoke(self, argv: list, runs: list, jobs_by_run: dict) -> tuple[int, str, str]:
        """Run main() with mocked GitHub data.

        Input: argv — arguments after the script name; runs — workflow runs;
        jobs_by_run — mapping of run id to job lists.
        Output: (exit status, stdout, stderr).

        Example:
            code, out, err = self.invoke(["--repo", "o/r", "--json"], runs, jobs)
        """
        stdout = io.StringIO()
        stderr = io.StringIO()

        def fake_recent_runs(repo, count, branch, event):
            return runs

        def fake_jobs_of(repo, run_id):
            return jobs_by_run[run_id]

        with patch.object(self.mod, "recent_runs", side_effect=fake_recent_runs), patch.object(
            self.mod, "jobs_of", side_effect=fake_jobs_of
        ), patch.object(sys, "argv", ["ci_minutes.py", *argv]), patch(
            "sys.stdout", stdout
        ), patch(
            "sys.stderr", stderr
        ):
            code = self.mod.main()
        return code, stdout.getvalue(), stderr.getvalue()

    def test_json_summary_rounds_billed_minutes_per_job(self):
        runs = [
            run_payload(1, "CI", "pull_request", "2026-01-01T00:00:00Z"),
            run_payload(2, "CI", "pull_request", "2026-01-01T01:00:00Z"),
        ]
        jobs = {
            1: [
                job_payload(
                    "unit",
                    "2026-01-01T00:00:00Z",
                    "2026-01-01T00:00:10Z",
                    "2026-01-01T00:00:40Z",
                )
            ],
            2: [
                job_payload(
                    "unit",
                    "2026-01-01T01:00:00Z",
                    "2026-01-01T01:00:05Z",
                    "2026-01-01T01:02:05Z",
                    conclusion="cancelled",
                )
            ],
        }
        code, out, err = self.invoke(["--repo", "owner/repo", "--json"], runs, jobs)
        self.assertEqual(code, 0, err)
        rows = json.loads(out)
        self.assertEqual(len(rows), 1)
        row = rows[0]
        self.assertEqual(row["workflow"], "CI")
        self.assertEqual(row["event"], "pull_request")
        self.assertEqual(row["job"], "unit")
        self.assertEqual(row["jobs"], 2)
        self.assertEqual(row["total_min"], 2.5)
        self.assertEqual(row["median_min"], 1.2)
        # 0.5 min -> 1 billed; 2.0 min -> 2 billed
        self.assertEqual(row["billed_min"], 3)
        self.assertEqual(row["median_queue_s"], 8)
        self.assertEqual(row["cancelled"], 1)

    def test_skips_jobs_without_a_valid_run_window(self):
        runs = [run_payload(1, "CI", "push", "2026-01-01T00:00:00Z")]
        jobs = {
            1: [
                job_payload("queued", "2026-01-01T00:00:00Z", None, None),
                job_payload(
                    "backwards",
                    "2026-01-01T00:00:00Z",
                    "2026-01-01T00:02:00Z",
                    "2026-01-01T00:01:00Z",
                ),
                job_payload(
                    "unit",
                    "2026-01-01T00:00:00Z",
                    "2026-01-01T00:00:00Z",
                    "2026-01-01T00:01:00Z",
                ),
            ]
        }
        code, out, err = self.invoke(["--repo", "owner/repo", "--json"], runs, jobs)
        self.assertEqual(code, 0, err)
        rows = json.loads(out)
        self.assertEqual([row["job"] for row in rows], ["unit"])

    def test_table_output_includes_header_and_row(self):
        runs = [run_payload(1, "CI", "push", "2026-01-01T00:00:00Z")]
        jobs = {
            1: [
                job_payload(
                    "unit",
                    "2026-01-01T00:00:00Z",
                    "2026-01-01T00:00:00Z",
                    "2026-01-01T00:03:00Z",
                )
            ]
        }
        code, out, err = self.invoke(["--repo", "owner/repo"], runs, jobs)
        self.assertEqual(code, 0, err)
        self.assertIn("1 runs from 2026-01-01T00:00:00Z to 2026-01-01T00:00:00Z", out)
        self.assertIn("workflow / event / job", out)
        self.assertIn("CI / push / unit", out)

    def test_no_completed_runs_exits_1(self):
        code, out, err = self.invoke(["--repo", "owner/repo"], [], {})
        self.assertEqual(code, 1)
        self.assertIn("no completed runs found", err)
        self.assertEqual(out, "")

    def test_gh_failure_exits_1(self):
        error = subprocess.CalledProcessError(1, ["gh"], stderr="HTTP 401\n")
        stdout = io.StringIO()
        stderr = io.StringIO()
        with patch.object(self.mod, "recent_runs", side_effect=error), patch(
            "sys.argv", ["ci_minutes.py", "--repo", "owner/repo"]
        ), patch("sys.stdout", stdout), patch("sys.stderr", stderr):
            code = self.mod.main()
        self.assertEqual(code, 1)
        self.assertIn("gh api failed: HTTP 401", stderr.getvalue())


if __name__ == "__main__":
    unittest.main()
