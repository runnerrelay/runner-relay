"""Unit tests for skills/slim-ci/scripts/plan_tests.py.

Each CLI case builds a scratch git repository, runs the planner, and checks the
JSON plan plus the exit status. Standard library only.
"""

from __future__ import annotations

import importlib.util
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PLANNER = ROOT / "skills" / "slim-ci" / "scripts" / "plan_tests.py"
MAP_PATH = ".github/ci-test-map.json"

DEFAULT_MAP = {
    "modules": {
        "billing": {
            "paths": ["src/billing/**"],
            "tests": ["tests/unit/billing"],
        },
        "api": {
            "paths": ["src/api/**", "openapi.yaml"],
            "tests": ["tests/unit/api"],
        },
        "shared": {
            "paths": ["src/shared/**"],
            "tests": ["tests/unit/shared", "tests/unit/billing", "tests/unit/api"],
        },
    },
    "full_run": [
        "pyproject.toml",
        "requirements*.txt",
        ".github/workflows/**",
        ".github/scripts/plan_tests.py",
        "tests/conftest.py",
    ],
    "no_tests": [
        "docs/**",
        "*.md",
        "LICENSE",
    ],
}


def load_planner():
    """Load plan_tests.py as a module.

    Input: none (uses PLANNER).
    Output: the imported module object.

    Example:
        planner = load_planner()
        planner.matches("src/billing/invoice.py", ["src/billing/**"])
    """
    spec = importlib.util.spec_from_file_location("plan_tests", PLANNER)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def git_env(quotepath: bool | None = None) -> dict:
    """Return an environment for git and the planner.

    Input: quotepath — True or False to force core.quotepath; None leaves the
    ambient git config unchanged.
    Output: a copy of os.environ with GIT_CONFIG_* set when quotepath is given.

    Example:
        env = git_env(quotepath=True)  # Git's default: quote non-ASCII paths
    """
    env = os.environ.copy()
    if quotepath is None:
        return env
    env["GIT_CONFIG_COUNT"] = "1"
    env["GIT_CONFIG_KEY_0"] = "core.quotepath"
    env["GIT_CONFIG_VALUE_0"] = "true" if quotepath else "false"
    return env


class ScratchRepo:
    """A temporary git repository with a test map and module sources."""

    def __init__(self, mapping: dict | None = None):
        """Create the repository, write the initial tree, and commit it.

        Input: mapping — test map dict; defaults to DEFAULT_MAP.
        Output: None. After construction, ``path`` is the repo root and
        ``base`` is the first commit SHA.

        Example:
            repo = ScratchRepo()
            repo.write("src/billing/invoice.py", "changed\\n")
            head = repo.commit("edit billing")
        """
        self._tmp = tempfile.TemporaryDirectory()
        self.path = Path(self._tmp.name)
        self.mapping = json.loads(json.dumps(mapping if mapping is not None else DEFAULT_MAP))
        self.git("init", "-q")
        self.git("config", "user.email", "planner@example.com")
        self.git("config", "user.name", "Planner Tests")
        self.git("config", "commit.gpgsign", "false")
        self._write_tree()
        self.base = self.commit("base")

    def close(self) -> None:
        """Delete the temporary repository.

        Input: none.
        Output: none.
        """
        self._tmp.cleanup()

    def git(self, *args: str, env: dict | None = None) -> str:
        """Run git in the scratch repository and return stdout.

        Input: args — git arguments after the ``git`` executable; env — optional
        process environment.
        Output: decoded stdout.

        Example:
            sha = repo.git("rev-parse", "HEAD").strip()
        """
        result = subprocess.run(
            ["git", *args],
            cwd=self.path,
            check=True,
            capture_output=True,
            text=True,
            env=env,
        )
        return result.stdout

    def write(self, relative: str, content: str = "x\n") -> Path:
        """Write a file under the repository root, creating parents.

        Input: relative — path relative to the repo root; content — file text.
        Output: the absolute Path that was written.

        Example:
            repo.write("docs/readme.md", "hello\\n")
        """
        target = self.path / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content, encoding="utf-8")
        return target

    def write_map(self, mapping: dict) -> None:
        """Replace the test map on disk (does not commit).

        Input: mapping — the full test map object.
        Output: none.

        Example:
            mapping = dict(repo.mapping)
            mapping["modules"] = {k: v for k, v in mapping["modules"].items() if k != "billing"}
            repo.write_map(mapping)
        """
        self.mapping = json.loads(json.dumps(mapping))
        self.write(MAP_PATH, json.dumps(self.mapping, indent=2) + "\n")

    def commit(self, message: str) -> str:
        """Stage every change and create a commit.

        Input: message — commit message.
        Output: the new HEAD SHA.

        Example:
            head = repo.commit("remove billing module")
        """
        self.git("add", "-A")
        self.git("commit", "-q", "-m", message)
        return self.git("rev-parse", "HEAD").strip()

    def plan(
        self,
        base: str,
        head: str = "HEAD",
        extra: list | None = None,
        cwd: Path | None = None,
        env: dict | None = None,
        map_path: str = MAP_PATH,
    ) -> subprocess.CompletedProcess:
        """Run plan_tests.py against this repository.

        Input: base/head — git revisions; extra — extra CLI flags; cwd — working
        directory (defaults to the repo root); env — process environment;
        map_path — ``--map`` value.
        Output: the completed process with stdout, stderr and returncode.

        Example:
            result = repo.plan(repo.base)
            payload = json.loads(result.stdout)
        """
        command = [
            sys.executable,
            str(PLANNER),
            "--base",
            base,
            "--head",
            head,
            "--map",
            map_path,
        ]
        if extra:
            command.extend(extra)
        return subprocess.run(
            command,
            cwd=cwd or self.path,
            capture_output=True,
            text=True,
            env=env,
        )

    def _write_tree(self) -> None:
        self.write("src/billing/invoice.py", "billing\n")
        self.write("src/api/app.py", "api\n")
        self.write("src/shared/util.py", "shared\n")
        self.write("openapi.yaml", "openapi: 3.0.0\n")
        self.write("tests/unit/billing/test_invoice.py", "ok\n")
        self.write("tests/unit/api/test_app.py", "ok\n")
        self.write("tests/unit/shared/test_util.py", "ok\n")
        self.write("tests/conftest.py", "\n")
        self.write("pyproject.toml", "[project]\nname = 'demo'\n")
        self.write("docs/guide.md", "docs\n")
        self.write("README.md", "readme\n")
        self.write("LICENSE", "MIT\n")
        self.write_map(self.mapping)


class PlannerTestCase(unittest.TestCase):
    def setUp(self):
        self.repo = ScratchRepo()

    def tearDown(self):
        self.repo.close()

    def parse(self, result: subprocess.CompletedProcess) -> dict:
        """Parse planner stdout as JSON.

        Input: result — CompletedProcess from ScratchRepo.plan.
        Output: the plan dict.

        Example:
            payload = self.parse(self.repo.plan(self.repo.base))
        """
        self.assertTrue(result.stdout.strip(), msg=result.stderr)
        return json.loads(result.stdout)


class DocumentedPlannerScenarios(PlannerTestCase):
    def test_changed_module_selects_its_tests(self):
        self.repo.write("src/billing/invoice.py", "changed\n")
        self.repo.commit("edit billing")
        result = self.repo.plan(self.repo.base)
        payload = self.parse(result)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(payload["full"], False)
        self.assertEqual(payload["modules"], ["billing"])
        self.assertEqual(payload["tests"], ["tests/unit/billing"])
        self.assertEqual(payload["unmapped"], [])
        self.assertEqual(payload["changed"], 1)

    def test_docs_only_change_selects_nothing(self):
        self.repo.write("docs/guide.md", "updated\n")
        self.repo.commit("docs")
        result = self.repo.plan(self.repo.base)
        payload = self.parse(result)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(payload["modules"], [])
        self.assertEqual(payload["tests"], [])
        self.assertEqual(payload["unmapped"], [])

    def test_unmapped_path_exits_2(self):
        self.repo.write("src/unknown/new.py", "new\n")
        self.repo.commit("unmapped")
        result = self.repo.plan(self.repo.base)
        payload = self.parse(result)
        self.assertEqual(result.returncode, 2)
        self.assertEqual(payload["unmapped"], ["src/unknown/new.py"])
        self.assertIn("src/unknown/new.py", result.stderr)

    def test_full_run_path_selects_every_module(self):
        self.repo.write("pyproject.toml", "[project]\nname = 'changed'\n")
        self.repo.commit("lockfile")
        result = self.repo.plan(self.repo.base)
        payload = self.parse(result)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertTrue(payload["full"])
        self.assertEqual(payload["modules"], ["api", "billing", "shared"])
        self.assertEqual(
            payload["tests"],
            ["tests/unit/api", "tests/unit/billing", "tests/unit/shared"],
        )

    def test_module_edited_in_map_runs_that_module(self):
        mapping = json.loads(json.dumps(self.repo.mapping))
        mapping["modules"]["billing"]["tests"] = ["tests/unit/billing", "tests/unit/shared"]
        self.repo.write_map(mapping)
        self.repo.commit("edit billing map entry")
        result = self.repo.plan(self.repo.base)
        payload = self.parse(result)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertFalse(payload["full"])
        self.assertEqual(payload["modules"], ["billing"])
        self.assertEqual(payload["tests"], ["tests/unit/billing", "tests/unit/shared"])

    def test_rule_edited_in_map_runs_everything(self):
        mapping = json.loads(json.dumps(self.repo.mapping))
        mapping["no_tests"] = mapping["no_tests"] + ["CHANGELOG"]
        self.repo.write_map(mapping)
        self.repo.commit("edit no_tests")
        result = self.repo.plan(self.repo.base)
        payload = self.parse(result)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertTrue(payload["full"])
        self.assertEqual(payload["modules"], ["api", "billing", "shared"])

    def test_file_moved_across_modules_runs_both(self):
        source = self.repo.path / "src/billing/invoice.py"
        destination = self.repo.path / "src/api/invoice.py"
        destination.write_text(source.read_text(encoding="utf-8"), encoding="utf-8")
        source.unlink()
        self.repo.commit("move invoice into api")
        result = self.repo.plan(self.repo.base)
        payload = self.parse(result)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(payload["modules"], ["api", "billing"])
        self.assertEqual(payload["tests"], ["tests/unit/api", "tests/unit/billing"])

    def test_all_zero_base_runs_everything(self):
        result = self.repo.plan("0" * 40)
        payload = self.parse(result)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertTrue(payload["full"])
        self.assertEqual(payload["modules"], ["api", "billing", "shared"])
        self.assertIsNone(payload["changed"])

    def test_missing_base_runs_everything(self):
        result = self.repo.plan("deadbeefdeadbeefdeadbeefdeadbeefdeadbeef")
        payload = self.parse(result)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertTrue(payload["full"])
        self.assertEqual(payload["modules"], ["api", "billing", "shared"])
        self.assertIsNone(payload["changed"])

    def test_added_module_in_map_runs_the_new_module(self):
        mapping = json.loads(json.dumps(self.repo.mapping))
        mapping["modules"]["reports"] = {
            "paths": ["src/reports/**"],
            "tests": ["tests/unit/reports"],
        }
        self.repo.write("src/reports/report.py", "report\n")
        self.repo.write_map(mapping)
        self.repo.commit("add reports module")
        result = self.repo.plan(self.repo.base)
        payload = self.parse(result)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertFalse(payload["full"])
        self.assertIn("reports", payload["modules"])
        self.assertIn("tests/unit/reports", payload["tests"])

    def test_renamed_module_in_map_runs_old_and_new_tests(self):
        mapping = json.loads(json.dumps(self.repo.mapping))
        mapping["modules"]["invoices"] = mapping["modules"].pop("billing")
        self.repo.write_map(mapping)
        self.repo.commit("rename billing to invoices")
        result = self.repo.plan(self.repo.base)
        payload = self.parse(result)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertFalse(payload["full"])
        self.assertEqual(payload["modules"], ["billing", "invoices"])
        self.assertEqual(payload["tests"], ["tests/unit/billing"])

    def test_subdirectory_run_uses_repo_root_paths(self):
        self.repo.write("src/api/app.py", "changed\n")
        self.repo.commit("edit api")
        subdir = self.repo.path / "src" / "api"
        result = self.repo.plan(self.repo.base, cwd=subdir)
        payload = self.parse(result)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(payload["modules"], ["api"])
        self.assertEqual(payload["tests"], ["tests/unit/api"])

    def test_deleted_map_exits_1(self):
        (self.repo.path / MAP_PATH).unlink()
        self.repo.commit("delete map")
        result = self.repo.plan(self.repo.base)
        self.assertEqual(result.returncode, 1)
        self.assertIn("cannot read the test map", result.stderr)

    def test_shared_module_also_runs_consumer_tests(self):
        self.repo.write("src/shared/util.py", "changed\n")
        self.repo.commit("edit shared")
        result = self.repo.plan(self.repo.base)
        payload = self.parse(result)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(payload["modules"], ["shared"])
        self.assertEqual(
            payload["tests"],
            ["tests/unit/api", "tests/unit/billing", "tests/unit/shared"],
        )

    def test_github_output_writes_plan_fields(self):
        self.repo.write("src/billing/invoice.py", "changed\n")
        self.repo.commit("edit billing")
        output_file = self.repo.path / "github_output.txt"
        env = os.environ.copy()
        env["GITHUB_OUTPUT"] = str(output_file)
        result = self.repo.plan(self.repo.base, extra=["--github-output"], env=env)
        self.assertEqual(result.returncode, 0, result.stderr)
        written = output_file.read_text(encoding="utf-8")
        self.assertIn("full=false\n", written)
        self.assertIn('modules=["billing"]\n', written)
        self.assertIn("tests=tests/unit/billing\n", written)

    def test_unreadable_map_json_exits_1(self):
        self.repo.write(MAP_PATH, "{not json\n")
        self.repo.commit("break map")
        result = self.repo.plan(self.repo.base)
        self.assertEqual(result.returncode, 1)
        self.assertIn("cannot read the test map", result.stderr)


class PlannerRegressions(PlannerTestCase):
    def test_removed_module_runs_its_old_tests(self):
        """Deleting a module from the map must still run that module's old tests.

        Rule 5 of references/test-map.md: modules whose entry was added, removed
        or changed run their tests. Source files stay untouched.
        """
        mapping = json.loads(json.dumps(self.repo.mapping))
        del mapping["modules"]["billing"]
        self.repo.write_map(mapping)
        self.repo.commit("remove billing module from the map")
        result = self.repo.plan(self.repo.base)
        payload = self.parse(result)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertFalse(payload["full"])
        self.assertEqual(payload["modules"], ["billing"])
        self.assertEqual(payload["tests"], ["tests/unit/billing"])
        self.assertEqual(payload["unmapped"], [])
        self.assertEqual(payload["changed"], 1)

    def test_quoted_filenames_with_default_quotepath(self):
        """Non-ASCII, quote and tab filenames must map under core.quotepath=true.

        Git's default quotes those paths in ``git diff --name-only``. The planner
        has to recover the real names or it reports them as unmapped (exit 2).
        """
        env = git_env(quotepath=True)
        self.repo.write("src/billing/café.py", "cafe\n")
        self.repo.write('src/billing/quote"file.py', "quote\n")
        self.repo.write("src/billing/tab\tfile.py", "tab\n")
        self.repo.commit("add special filenames")

        quoted = self.repo.git(
            "diff",
            "--name-only",
            "--no-renames",
            f"{self.repo.base}...HEAD",
            env=env,
        )
        self.assertIn("caf\\303\\251.py", quoted)
        self.assertIn('quote\\"file.py', quoted)
        self.assertIn("tab\\tfile.py", quoted)

        result = self.repo.plan(self.repo.base, env=env)
        payload = self.parse(result)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(payload["unmapped"], [])
        self.assertEqual(payload["modules"], ["billing"])
        self.assertEqual(payload["tests"], ["tests/unit/billing"])
        self.assertEqual(payload["changed"], 3)


class PlannerHelpers(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.planner = load_planner()

    def test_matches_fnmatch_patterns(self):
        self.assertTrue(self.planner.matches("src/billing/invoice.py", ["src/billing/**"]))
        self.assertTrue(self.planner.matches("docs/guide.md", ["docs/**", "*.md"]))
        self.assertFalse(self.planner.matches("src/api/app.py", ["src/billing/**"]))

    def test_load_map_rejects_missing_modules(self):
        with self.assertRaises(ValueError):
            self.planner.load_map("{}", "map.json")

    def test_plan_selects_changed_module_without_git(self):
        table = self.planner.load_map(json.dumps(DEFAULT_MAP), "map.json")
        result = self.planner.plan(table, ["src/api/app.py"], table, MAP_PATH)
        self.assertEqual(result["modules"], ["api"])
        self.assertEqual(result["tests"], ["tests/unit/api"])
        self.assertEqual(result["unmapped"], [])


if __name__ == "__main__":
    unittest.main()
