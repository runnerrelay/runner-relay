#!/usr/bin/env python3
"""Turn a git diff into the test directories to run, using a test map.

Format and rules: references/test-map.md. Standard library only.

    python3 plan_tests.py --base origin/main [--head HEAD] [--map .github/ci-test-map.json] [--github-output]

Prints a JSON plan. Exit status: 0 for a plan, 2 when changed paths are not in the map,
1 for a usage error or an unreadable map.
"""

import argparse
import fnmatch
import json
import os
import subprocess
import sys

DEFAULT_MAP = ".github/ci-test-map.json"


def git(*args: str) -> str:
    return subprocess.run(["git", *args], check=True, capture_output=True, text=True).stdout


def matches(path: str, patterns: list) -> bool:
    return any(fnmatch.fnmatchcase(path, pattern) for pattern in patterns)


def changed_paths(base: str, head: str) -> list:
    """Return the paths changed between two revisions.

    Input: base, head — git revisions. The diff uses ``base...head`` (merge base)
    and ``--no-renames`` so a moved file lists both the old and the new path.
    ``-z`` keeps names NUL-separated and unquoted, including when
    ``core.quotepath=true`` would otherwise escape non-ASCII bytes, quotes and tabs.
    Output: a list of repository-root-relative paths.

    Example:
        changed_paths("origin/main", "HEAD")  # ["src/billing/café.py"]
    """
    listed = git("diff", "--name-only", "-z", "--no-renames", f"{base}...{head}")
    return [path for path in listed.split("\0") if path]


def module_tests(table: dict, old_table, name: str) -> list:
    """Return the test directories for a module in the new or old map.

    Input: table — map at head; old_table — map at base, or None; name — module name.
    A removed module is absent from ``table`` and is read from ``old_table``.
    Output: the module's ``tests`` list, or an empty list if neither map has it.

    Example:
        module_tests(new_map, old_map, "billing")  # ["tests/unit/billing"]
    """
    modules = table["modules"]
    if name in modules:
        return modules[name]["tests"]
    if old_table:
        old_module = old_table.get("modules", {}).get(name)
        if isinstance(old_module, dict):
            return list(old_module.get("tests", []))
    return []


def load_map(text: str, where: str) -> dict:
    table = json.loads(text)
    modules = table.get("modules")
    if not isinstance(modules, dict):
        raise ValueError(f"{where}: 'modules' must be an object")
    for name, module in modules.items():
        if not isinstance(module, dict) or not all(isinstance(module.get(key), list) for key in ("paths", "tests")):
            raise ValueError(f"{where}: module {name!r} needs a 'paths' list and a 'tests' list")
    for key in ("full_run", "no_tests"):
        if not isinstance(table.get(key, []), list):
            raise ValueError(f"{where}: '{key}' must be a list")
    return table


def usable(commit: str) -> bool:
    if not commit or set(commit) <= {"0"}:
        return False
    try:
        git("cat-file", "-e", f"{commit}^{{commit}}")
        return True
    except subprocess.CalledProcessError:
        return False


def plan(table: dict, changed: list, old_table, map_path: str) -> dict:
    modules = table["modules"]
    full = False
    selected = set()
    unmapped = []
    for path in changed:
        if path == map_path:
            rules_changed = old_table is None or any(
                old_table.get(key, []) != table.get(key, []) for key in ("full_run", "no_tests")
            )
            if rules_changed:
                full = True
            else:
                # Added, removed or edited entries: compare the union of names so a
                # deleted module still selects the tests it listed at the base.
                old_modules = old_table["modules"]
                selected.update(
                    name
                    for name in set(modules) | set(old_modules)
                    if old_modules.get(name) != modules.get(name)
                )
        elif matches(path, table.get("full_run", [])):
            full = True
        elif matches(path, table.get("no_tests", [])):
            continue
        else:
            owners = [name for name, module in modules.items() if matches(path, module["paths"])]
            if owners:
                selected.update(owners)
            else:
                unmapped.append(path)
    if full:
        selected = set(modules)
    tests = sorted({test for name in selected for test in module_tests(table, old_table, name)})
    return {"full": full, "modules": sorted(selected), "tests": tests, "unmapped": unmapped, "changed": len(changed)}


def main() -> int:
    parser = argparse.ArgumentParser(description="Choose the tests to run from a git diff and a test map.")
    parser.add_argument("--base", required=True, help="pull request base commit, or the previous head of a push")
    parser.add_argument("--head", default="HEAD")
    parser.add_argument("--map", default=DEFAULT_MAP, help=f"test map path in the repository (default {DEFAULT_MAP})")
    parser.add_argument("--github-output", action="store_true", help="also write full, modules, tests to $GITHUB_OUTPUT")
    args = parser.parse_args()

    try:
        table = load_map(git("show", f"{args.head}:{args.map}"), f"{args.head}:{args.map}")
    except (subprocess.CalledProcessError, ValueError, json.JSONDecodeError) as error:
        print(f"cannot read the test map {args.map} at {args.head}: {error}", file=sys.stderr)
        return 1

    if usable(args.base):
        # Three dots: changes on the head side since the merge base. --no-renames lists both
        # the old and the new path of a moved file, so both modules run.
        changed = changed_paths(args.base, args.head)
        try:
            old_table = load_map(git("show", f"{args.base}:{args.map}"), f"{args.base}:{args.map}")
        except (subprocess.CalledProcessError, ValueError, json.JSONDecodeError):
            old_table = None
        result = plan(table, changed, old_table, args.map)
    else:
        result = plan(table, [], None, args.map)
        result.update(full=True, modules=sorted(table["modules"]), changed=None)
        result["tests"] = sorted({test for module in table["modules"].values() for test in module["tests"]})

    print(json.dumps(result))
    if args.github_output and os.environ.get("GITHUB_OUTPUT"):
        with open(os.environ["GITHUB_OUTPUT"], "a", encoding="utf-8") as out:
            out.write(f"full={'true' if result['full'] else 'false'}\n")
            out.write(f"modules={json.dumps(result['modules'])}\n")
            out.write(f"tests={' '.join(result['tests'])}\n")
    if result["unmapped"]:
        print(
            f"not in the test map: {', '.join(result['unmapped'])}. "
            f"Add each path to a module, to full_run or to no_tests in {args.map}.",
            file=sys.stderr,
        )
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
