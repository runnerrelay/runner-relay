#!/usr/bin/env python3
"""Check skill docs for sibling-plugin phrasing and snippet alignment.

Standard library only.

    python3 scripts/check_docs.py [--root PATH]

Exit status: 0 when every check passes, 1 when a mismatch is found, 2 for a
usage or I/O error.

Checks:
- Markdown under skills/ must not refer to another skill as living
  "in this plugin" or "in the same plugin". Those phrases break when a skill
  is installed on its own. Link to a public URL or keep the reference
  self-contained, as in PR #6.
- skills/slim-ci/references/workflow-snippets.md must follow the behavior
  documented in skills/slim-ci/SKILL.md:
  - a push to the default branch diffs against the last commit whose run
    passed, not github.event.before;
  - the required-check aggregate prints the tests that did not run.

Example:
    python3 scripts/check_docs.py
    python3 scripts/check_docs.py --root /path/to/runner-relay
"""

from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

SIBLING_PHRASES = ("in this plugin", "in the same plugin")
SKILL_REL = Path("skills/slim-ci/SKILL.md")
SNIPPETS_REL = Path("skills/slim-ci/references/workflow-snippets.md")
PLAN_HEADING = "Plan, test, one required check"

# Documented slim-ci rules that the snippets must implement.
DIFF_BASE_RULE = re.compile(
    r"push to the default branch against the last commit whose run passed",
    re.IGNORECASE,
)
DID_NOT_RUN_RULE = re.compile(
    r"print the tests that did not run",
    re.IGNORECASE,
)
PASSED_RUN_LOOKUP = re.compile(
    r"gh run list[\s\S]{0,200}--status success|--status success[\s\S]{0,200}gh run list",
    re.IGNORECASE,
)
PRINT_DID_NOT_RUN = re.compile(
    r"""print\(\s*['"]tests that did not run:""",
    re.IGNORECASE,
)
PRINT_TESTS_RUN = re.compile(
    r"""print\(\s*['"]tests run:""",
    re.IGNORECASE,
)


def read_text(path: Path) -> str:
    """Return the UTF-8 contents of path.

    Input: path to an existing file.
    Output: file contents as a string.
    Example:
        read_text(Path("skills/slim-ci/SKILL.md"))
    """
    return path.read_text(encoding="utf-8")


def markdown_files(skills_dir: Path) -> list[Path]:
    """Return Markdown files under skills_dir, sorted by path.

    Input: the skills/ directory.
    Output: a list of .md paths.
    Example:
        markdown_files(Path("skills"))
    """
    return sorted(path for path in skills_dir.rglob("*.md") if path.is_file())


def find_sibling_skill_refs(skills_dir: Path, repo_root: Path) -> list[str]:
    """Find sibling-skill phrasing that assumes every skill ships together.

    Input:
        skills_dir: directory that holds the skill folders.
        repo_root: repository root, used to print relative paths.
    Output: a list of human-readable error strings, empty when clean.
    Example:
        find_sibling_skill_refs(Path("skills"), Path("."))
    """
    errors = []
    for path in markdown_files(skills_dir):
        for lineno, line in enumerate(read_text(path).splitlines(), start=1):
            lowered = line.lower()
            for phrase in SIBLING_PHRASES:
                if phrase in lowered:
                    rel = path.relative_to(repo_root)
                    errors.append(
                        f"{rel}:{lineno}: sibling-skill reference {phrase!r}; "
                        "link to a public URL or keep the reference self-contained"
                    )
    return errors


def extract_section(markdown: str, heading: str) -> str:
    """Return the body of a level-2 Markdown heading, or an empty string.

    Input:
        markdown: full Markdown document.
        heading: heading text without the leading hashes.
    Output: text from that heading until the next level-2 heading.
    Example:
        extract_section(snippets, "Plan, test, one required check")
    """
    pattern = re.compile(
        rf"^## {re.escape(heading)}\s*$",
        re.MULTILINE,
    )
    match = pattern.search(markdown)
    if not match:
        return ""
    rest = markdown[match.end() :]
    next_heading = re.search(r"^## ", rest, re.MULTILINE)
    if next_heading:
        return rest[: next_heading.start()]
    return rest


def strip_yaml_comments(text: str) -> str:
    """Drop YAML comments so a mention in a comment cannot satisfy a check.

    Input: Markdown that may contain fenced YAML.
    Output: the same text with unquoted # comments removed from each line.
    Example:
        strip_yaml_comments('BASE: foo  # last passed commit')
        # 'BASE: foo  '
    """
    stripped_lines = []
    for line in text.splitlines():
        in_single = False
        in_double = False
        cut = len(line)
        for index, char in enumerate(line):
            if char == "'" and not in_double:
                in_single = not in_single
            elif char == '"' and not in_single:
                in_double = not in_double
            elif char == "#" and not in_single and not in_double:
                cut = index
                break
        stripped_lines.append(line[:cut])
    return "\n".join(stripped_lines)


def check_diff_base(skill_text: str, snippets_text: str) -> list[str]:
    """Require the plan snippet to use the last passed commit on default-branch pushes.

    Input:
        skill_text: contents of skills/slim-ci/SKILL.md.
        snippets_text: contents of workflow-snippets.md.
    Output: a list of error strings, empty when the snippet matches SKILL.md.
    Example:
        check_diff_base(skill_md, snippets_md)
    """
    if not DIFF_BASE_RULE.search(skill_text):
        return []

    section = extract_section(snippets_text, PLAN_HEADING)
    if not section:
        return [
            f"{SNIPPETS_REL}: missing section {PLAN_HEADING!r} needed to check the diff base"
        ]

    uncommented = strip_yaml_comments(section)
    errors = []
    if "github.event.before" in uncommented:
        errors.append(
            f"{SNIPPETS_REL}: plan example uses github.event.before, but "
            f"{SKILL_REL} says a default-branch push diffs against the last "
            "commit whose run passed"
        )
    if not PASSED_RUN_LOOKUP.search(uncommented):
        errors.append(
            f"{SNIPPETS_REL}: plan example does not look up the last successful "
            f"run; {SKILL_REL} requires that base for a default-branch push"
        )
    if "github.event.pull_request.base.sha" not in uncommented:
        errors.append(
            f"{SNIPPETS_REL}: plan example does not diff a pull request against "
            "github.event.pull_request.base.sha"
        )
    return errors


def check_required_check_output(skill_text: str, snippets_text: str) -> list[str]:
    """Require the aggregate snippet to print tests that did not run.

    Input:
        skill_text: contents of skills/slim-ci/SKILL.md.
        snippets_text: contents of workflow-snippets.md.
    Output: a list of error strings, empty when the snippet matches SKILL.md.
    Example:
        check_required_check_output(skill_md, snippets_md)
    """
    if not DID_NOT_RUN_RULE.search(skill_text):
        return []

    section = extract_section(snippets_text, PLAN_HEADING)
    if not section:
        return [
            f"{SNIPPETS_REL}: missing section {PLAN_HEADING!r} needed to check "
            "the required-check output"
        ]

    errors = []
    if PRINT_TESTS_RUN.search(section):
        errors.append(
            f"{SNIPPETS_REL}: aggregate snippet prints 'tests run:', but "
            f"{SKILL_REL} says to print the tests that did not run"
        )
    if not PRINT_DID_NOT_RUN.search(section):
        errors.append(
            f"{SNIPPETS_REL}: aggregate snippet does not print the tests that "
            f"did not run, which {SKILL_REL} requires"
        )
    return errors


def check_docs(repo_root: Path) -> list[str]:
    """Run every documentation consistency check under repo_root.

    Input: repository root that contains skills/.
    Output: a list of error strings, empty when all checks pass.
    Example:
        check_docs(Path("."))
    """
    errors = []
    skills_dir = repo_root / "skills"
    skill_path = repo_root / SKILL_REL
    snippets_path = repo_root / SNIPPETS_REL

    if not skills_dir.is_dir():
        return [f"{skills_dir}: skills directory is missing"]

    errors.extend(find_sibling_skill_refs(skills_dir, repo_root))

    missing = [path for path in (skill_path, snippets_path) if not path.is_file()]
    if missing:
        errors.extend(f"{path.relative_to(repo_root)}: file is missing" for path in missing)
        return errors

    skill_text = read_text(skill_path)
    snippets_text = read_text(snippets_path)
    errors.extend(check_diff_base(skill_text, snippets_text))
    errors.extend(check_required_check_output(skill_text, snippets_text))
    return errors


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    """Parse command-line arguments.

    Input: argv list, or None to use sys.argv.
    Output: parsed arguments with a root path.
    Example:
        parse_args(["--root", "."])
    """
    parser = argparse.ArgumentParser(
        description="Check skill docs for sibling-plugin phrasing and snippet alignment."
    )
    parser.add_argument(
        "--root",
        default=".",
        help="repository root (default: current directory)",
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    """Run the checks and print each failure.

    Input: optional argv list.
    Output: process exit code (0 pass, 1 mismatch, 2 usage/I/O error).
    Example:
        raise SystemExit(main())
    """
    args = parse_args(argv)
    repo_root = Path(args.root).resolve()
    try:
        errors = check_docs(repo_root)
    except OSError as error:
        print(f"check_docs.py: {error}", file=sys.stderr)
        return 2

    if errors:
        print("documentation checks failed:", file=sys.stderr)
        for error in errors:
            print(f"  {error}", file=sys.stderr)
        return 1

    print("documentation checks passed")
    return 0


if __name__ == "__main__":
    sys.exit(main())
