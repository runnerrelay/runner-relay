#!/usr/bin/env python3
"""Check plugin manifest version parity and skill-change version bumps.

The three published version strings must stay identical:

- ``.claude-plugin/marketplace.json`` (the ``slim-ci`` plugin entry)
- ``.claude-plugin/plugin.json``
- ``.cursor-plugin/plugin.json``

When ``--base`` is given, any change under ``skills/`` relative to that ref
also requires the shared version to be a valid semver strictly greater than
the base ref's version.

Usage:
    python3 scripts/check_versions.py
    python3 scripts/check_versions.py --base origin/main

Examples:
    python3 scripts/check_versions.py
    # versions agree: 1.2.1

    python3 scripts/check_versions.py --base origin/main
    # skills/ unchanged, or skills/ changed and version bumped

Exit codes:
    0  checks passed
    1  version mismatch, invalid semver, or missing bump after a skills/ change
    2  usage error, missing files, or git failure
"""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
from pathlib import Path
from typing import Any


REPO_ROOT = Path(__file__).resolve().parent.parent

MARKETPLACE_PATH = Path(".claude-plugin/marketplace.json")
CLAUDE_PLUGIN_PATH = Path(".claude-plugin/plugin.json")
CURSOR_PLUGIN_PATH = Path(".cursor-plugin/plugin.json")
SLIM_CI_PLUGIN_NAME = "slim-ci"
SKILLS_PREFIX = "skills/"

# Official SemVer 2.0.0 regex: https://semver.org/#is-there-a-suggested-regular-expression-regex-to-check-a-semver-string
SEMVER_RE = re.compile(
    r"^(?P<major>0|[1-9]\d*)\.(?P<minor>0|[1-9]\d*)\.(?P<patch>0|[1-9]\d*)"
    r"(?:-(?P<prerelease>(?:0|[1-9]\d*|\d*[a-zA-Z-][0-9a-zA-Z-]*)"
    r"(?:\.(?:0|[1-9]\d*|\d*[a-zA-Z-][0-9a-zA-Z-]*))*))"
    r"?(?:\+(?P<build>[0-9a-zA-Z-]+(?:\.[0-9a-zA-Z-]+)*))?$"
)


class CheckError(Exception):
    """A version rule failed."""


class UsageError(Exception):
    """The check could not run (missing file, bad git ref, invalid JSON)."""


def parse_semver(version: str) -> tuple[int, int, int, tuple[Any, ...] | None]:
    """Parse a semver string into a comparable value.

    Input:
        version: candidate version string, for example ``\"1.2.1\"``.

    Output:
        ``(major, minor, patch, prerelease)``. ``prerelease`` is ``None`` for a
        final release, otherwise a tuple of identifier values where numbers sort
        before strings.

    Example:
        >>> parse_semver("1.2.1")[0:3]
        (1, 2, 1)
        >>> parse_semver("1.2.1-rc.1")[3]
        (('str', 'rc'), ('num', 1))
    """
    match = SEMVER_RE.fullmatch(version)
    if match is None:
        raise CheckError(f"{version!r} is not a valid semver string")

    prerelease: tuple[Any, ...] | None = None
    raw_prerelease = match.group("prerelease")
    if raw_prerelease is not None:
        identifiers: list[tuple[str, Any]] = []
        for part in raw_prerelease.split("."):
            if part.isdigit():
                identifiers.append(("num", int(part)))
            else:
                identifiers.append(("str", part))
        prerelease = tuple(identifiers)

    return (
        int(match.group("major")),
        int(match.group("minor")),
        int(match.group("patch")),
        prerelease,
    )


def semver_sort_key(version: str) -> tuple[Any, ...]:
    """Return a sort key that follows SemVer precedence.

    Input:
        version: valid semver string.

    Output:
        Tuple usable as a ``sorted`` / ``max`` key. A final release sorts after
        any prerelease of the same core version.

    Example:
        >>> semver_sort_key("1.2.1") > semver_sort_key("1.2.1-rc.1")
        True
    """
    major, minor, patch, prerelease = parse_semver(version)
    if prerelease is None:
        return (major, minor, patch, 1, ())
    return (major, minor, patch, 0, prerelease)


def compare_semver(left: str, right: str) -> int:
    """Compare two semver strings.

    Input:
        left, right: valid semver strings.

    Output:
        -1 if left < right, 0 if equal, 1 if left > right. Build metadata is
        ignored, matching the SemVer precedence rules.

    Example:
        >>> compare_semver("1.2.1", "1.2.0")
        1
        >>> compare_semver("1.2.1", "1.2.1")
        0
    """
    left_parsed = parse_semver(left)
    right_parsed = parse_semver(right)
    left_core, left_pre = left_parsed[:3], left_parsed[3]
    right_core, right_pre = right_parsed[:3], right_parsed[3]

    if left_core != right_core:
        return 1 if left_core > right_core else -1
    if left_pre is None and right_pre is None:
        return 0
    if left_pre is None:
        return 1
    if right_pre is None:
        return -1

    for left_id, right_id in zip(left_pre, right_pre):
        if left_id == right_id:
            continue
        left_kind, left_value = left_id
        right_kind, right_value = right_id
        if left_kind != right_kind:
            return -1 if left_kind == "num" else 1
        return 1 if left_value > right_value else -1

    if len(left_pre) == len(right_pre):
        return 0
    return 1 if len(left_pre) > len(right_pre) else -1


def load_json_file(path: Path) -> Any:
    """Load JSON from a work-tree file.

    Input:
        path: path relative to the repository root.

    Output:
        Parsed JSON value.

    Example:
        >>> isinstance(load_json_file(Path(".claude-plugin/plugin.json")), dict)
        True
    """
    full_path = REPO_ROOT / path
    try:
        text = full_path.read_text(encoding="utf-8")
    except FileNotFoundError as exc:
        raise UsageError(f"missing file: {path}") from exc
    try:
        return json.loads(text)
    except json.JSONDecodeError as exc:
        raise UsageError(f"{path}: invalid JSON ({exc})") from exc


def git_output(args: list[str]) -> str:
    """Run a git command in the repository root and return stdout.

    Input:
        args: git arguments after the ``git`` executable, for example
        ``[\"rev-parse\", \"--verify\", \"origin/main\"]``.

    Output:
        Decoded stdout with a trailing newline stripped.

    Example:
        >>> git_output(["rev-parse", "--is-inside-work-tree"]).strip()
        'true'
    """
    try:
        completed = subprocess.run(
            ["git", *args],
            cwd=REPO_ROOT,
            check=True,
            capture_output=True,
            text=True,
        )
    except FileNotFoundError as exc:
        raise UsageError("git is required for --base comparisons") from exc
    except subprocess.CalledProcessError as exc:
        detail = (exc.stderr or exc.stdout or "").strip()
        raise UsageError(f"git {' '.join(args)} failed: {detail}") from exc
    return completed.stdout


def load_json_from_ref(ref: str, path: Path) -> Any:
    """Load JSON for ``path`` as it existed at ``ref``.

    Input:
        ref: git ref, for example ``origin/main``.
        path: path relative to the repository root.

    Output:
        Parsed JSON value from that blob.

    Example:
        >>> data = load_json_from_ref("HEAD", Path(".claude-plugin/plugin.json"))
        >>> isinstance(data, dict)
        True
    """
    blob = git_output(["show", f"{ref}:{path.as_posix()}"])
    try:
        return json.loads(blob)
    except json.JSONDecodeError as exc:
        raise UsageError(f"{ref}:{path}: invalid JSON ({exc})") from exc


def marketplace_slim_ci_version(data: Any, source: str) -> str:
    """Return the ``slim-ci`` version from a marketplace manifest.

    Input:
        data: parsed marketplace JSON.
        source: label used in error messages, for example the file path.

    Output:
        Version string from the ``slim-ci`` plugin entry.

    Example:
        >>> marketplace_slim_ci_version(
        ...     {"plugins": [{"name": "slim-ci", "version": "1.2.1"}]},
        ...     "marketplace.json",
        ... )
        '1.2.1'
    """
    if not isinstance(data, dict):
        raise CheckError(f"{source}: marketplace manifest must be a JSON object")
    plugins = data.get("plugins")
    if not isinstance(plugins, list):
        raise CheckError(f"{source}: 'plugins' must be an array")

    matches = [
        plugin
        for plugin in plugins
        if isinstance(plugin, dict) and plugin.get("name") == SLIM_CI_PLUGIN_NAME
    ]
    if not matches:
        raise CheckError(f"{source}: no plugin entry named {SLIM_CI_PLUGIN_NAME!r}")
    if len(matches) > 1:
        raise CheckError(
            f"{source}: multiple plugin entries named {SLIM_CI_PLUGIN_NAME!r}"
        )

    version = matches[0].get("version")
    if not isinstance(version, str) or not version:
        raise CheckError(
            f"{source}: {SLIM_CI_PLUGIN_NAME} entry is missing a string 'version'"
        )
    return version


def plugin_json_version(data: Any, source: str) -> str:
    """Return the ``version`` field from a plugin manifest.

    Input:
        data: parsed plugin JSON.
        source: label used in error messages.

    Output:
        Version string.

    Example:
        >>> plugin_json_version({"version": "1.2.1"}, "plugin.json")
        '1.2.1'
    """
    if not isinstance(data, dict):
        raise CheckError(f"{source}: plugin manifest must be a JSON object")
    version = data.get("version")
    if not isinstance(version, str) or not version:
        raise CheckError(f"{source}: missing a string 'version'")
    return version


def collect_versions(loader) -> dict[str, str]:
    """Read the three published version strings.

    Input:
        loader: callable ``path -> parsed JSON`` for the current tree or a git ref.

    Output:
        Mapping of source label to version string.

    Example:
        >>> versions = collect_versions(load_json_file)
        >>> sorted(versions)
        ['.claude-plugin/marketplace.json (slim-ci)', '.claude-plugin/plugin.json', '.cursor-plugin/plugin.json']
    """
    marketplace_label = f"{MARKETPLACE_PATH.as_posix()} ({SLIM_CI_PLUGIN_NAME})"
    return {
        marketplace_label: marketplace_slim_ci_version(
            loader(MARKETPLACE_PATH), marketplace_label
        ),
        CLAUDE_PLUGIN_PATH.as_posix(): plugin_json_version(
            loader(CLAUDE_PLUGIN_PATH), CLAUDE_PLUGIN_PATH.as_posix()
        ),
        CURSOR_PLUGIN_PATH.as_posix(): plugin_json_version(
            loader(CURSOR_PLUGIN_PATH), CURSOR_PLUGIN_PATH.as_posix()
        ),
    }


def require_matching_semver(versions: dict[str, str]) -> str:
    """Require every source to carry the same valid semver.

    Input:
        versions: mapping of source label to version string.

    Output:
        The shared version string.

    Example:
        >>> require_matching_semver({"a": "1.2.1", "b": "1.2.1"})
        '1.2.1'
    """
    parsed: dict[str, str] = {}
    errors: list[str] = []
    for source, version in versions.items():
        try:
            parse_semver(version)
        except CheckError as exc:
            errors.append(f"{source}: {exc}")
        parsed[source] = version

    unique = sorted(set(parsed.values()))
    if len(unique) != 1:
        details = ", ".join(f"{source}={version}" for source, version in parsed.items())
        errors.append(f"version mismatch across plugin manifests: {details}")

    if errors:
        raise CheckError("; ".join(errors))
    return unique[0]


def skills_changed_against(base: str) -> list[str]:
    """List files under ``skills/`` that differ from ``base``.

    Input:
        base: git ref to compare against, for example ``origin/main``.

    Output:
        Sorted unique paths under ``skills/``, including untracked files.

    Example:
        >>> isinstance(skills_changed_against("HEAD"), list)
        True
    """
    git_output(["rev-parse", "--verify", f"{base}^{{commit}}"])
    diff_paths = git_output(["diff", "--name-only", base, "--", "skills"]).splitlines()
    untracked = git_output(
        ["ls-files", "--others", "--exclude-standard", "--", "skills"]
    ).splitlines()
    paths = {
        path
        for path in diff_paths + untracked
        if path == "skills" or path.startswith(SKILLS_PREFIX)
    }
    return sorted(paths)


def check_versions(base: str | None) -> str:
    """Run parity checks and, when ``base`` is set, the skills bump check.

    Input:
        base: optional git ref. ``None`` skips the bump comparison.

    Output:
        Human-readable success summary.

    Example:
        >>> "versions agree" in check_versions(None)
        True
    """
    current_versions = collect_versions(load_json_file)
    current_version = require_matching_semver(current_versions)

    if base is None:
        return f"versions agree: {current_version}"

    changed = skills_changed_against(base)
    if not changed:
        return (
            f"versions agree: {current_version}; "
            f"no skills/ changes vs {base}"
        )

    def load_base(path: Path) -> Any:
        return load_json_from_ref(base, path)

    base_versions = collect_versions(load_base)
    # Compare against the highest base version so a drifted base still
    # requires a real bump of every published string.
    for version in base_versions.values():
        parse_semver(version)
    base_version = max(base_versions.values(), key=semver_sort_key)

    if compare_semver(current_version, base_version) <= 0:
        changed_preview = ", ".join(changed[:8])
        extra = "" if len(changed) <= 8 else f" (+{len(changed) - 8} more)"
        raise CheckError(
            f"skills/ changed vs {base} ({changed_preview}{extra}) but version "
            f"{current_version} is not greater than base version {base_version}"
        )

    return (
        f"versions agree: {current_version}; "
        f"skills/ changed vs {base} and version bumped from {base_version}"
    )


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    """Parse command-line arguments.

    Input:
        argv: argument list without the program name, or ``None`` for ``sys.argv``.

    Output:
        Parsed namespace with optional ``base``.

    Example:
        >>> parse_args(["--base", "origin/main"]).base
        'origin/main'
    """
    parser = argparse.ArgumentParser(
        description=(
            "Verify plugin manifest versions match and that skills/ changes "
            "bump the version."
        )
    )
    parser.add_argument(
        "--base",
        help="git ref to compare against (for example origin/main on a pull request)",
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    """Entry point.

    Input:
        argv: optional argument list for tests.

    Output:
        Process exit code: 0 on success, 1 on a failed check, 2 on usage errors.

    Example:
        >>> main([]) in (0, 1, 2)
        True
    """
    args = parse_args(argv)
    try:
        summary = check_versions(args.base)
    except CheckError as exc:
        print(f"check_versions: {exc}", file=sys.stderr)
        return 1
    except UsageError as exc:
        print(f"check_versions: {exc}", file=sys.stderr)
        return 2
    print(f"check_versions: {summary}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
