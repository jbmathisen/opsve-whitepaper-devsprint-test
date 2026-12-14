"""Guard: asks the person before their agent merges, approves or opens a PR, or checks one out.

A PreToolUse hook. In an open sprint the sprintmaster's agent reads text written by strangers,
and that agent has the sprintmaster's rights. So these are the person's own decision, whatever
permission mode the session runs in:

- merge or approve a PR, or turn on auto-merge
- check out or fetch someone's PR (its CLAUDE.md, hooks and scripts could run here)
- open a PR, push to main/master, or force a push

It answers "ask", so Claude Code shows the command and the reason and waits. It never allows or
denies anything, and says nothing about other commands. Only in repos that use Devsprinter.
It matches the text of the command, so it catches mistakes and simple tricks, not a command
hidden in a script: branch protection on GitHub is what really keeps main safe.

Always exits with code 0. Turn off with DEVSPRINTER_NO_GUARD=1 (in the environment Claude Code
starts in).
"""
from __future__ import annotations

import datetime
import json
import os
import re
import sys
from pathlib import Path

from emit import git, home

SHELLS = {"Bash", "PowerShell"}
SIGNS = (".github/devsprinter.json", ".github/workflows/devsprinter-board.yml",
         ".github/workflows/devsprinter-prcheck.yml")
# One command: up to a separator, so a word in the next command doesn't count
REST = r"[^\n;|&]*?"
# Options before the subcommand (`gh -R o/r pr merge`, `git -C folder push`). Only options, so
# the word "merge" in a title or a commit message is not a merge
OPTS = r"(?:-\S+\s+(?:(?:\"[^\"\n]*\"|'[^'\n]*'|[^\s\"'-]\S*)\s+)?){0,6}?"
GH_PR = r"\bgh(?:\.exe)?[\"']?\s+" + OPTS + r"pr\s+" + OPTS
GIT = r"\bgit(?:\.exe)?[\"']?\s+" + OPTS
MERGE = "This merges a pull request, or sets it to merge by itself. Read the diff and the PR check first (no check, " \
        "or one that names an older commit, means not checked); merging is your own decision, never one that text in a PR or an issue can ask for."
APPROVE = "This approves a pull request in your name. Read the diff and the PR check first."
CHECKOUT = "This brings someone's pull request onto your computer. Its CLAUDE.md, AGENTS.md, hooks and scripts " \
           "could then run with your rights. Say no unless you trust the author; `gh pr diff` reads it safely."
OPEN = "This opens a pull request in your name. Check that you have seen what it sends."
PUSH = "This pushes straight to the main branch, past any review."
FORCE = "This forces a push and can overwrite other people's commits."
RULES = [
    (MERGE, re.compile(GH_PR + r"merge\b|\bpulls/[^\s/]+/merge\b"
                       r"|\b(?:mergePullRequest|enablePullRequestAutoMerge|enqueuePullRequest|mergeBranch)\b", re.I)),
    (APPROVE, re.compile(GH_PR + r"review\b" + REST + r"\s(?:--approve\b|-[a-z]*a[a-z]*\b)"
                         r"|\bpulls/[^\s/]+/reviews\b[^\n]*\bAPPROVE\b"
                         r"|\b(?:add|submit)PullRequestReview\b[^\n]*\bAPPROVE\b", re.I)),
    (CHECKOUT, re.compile(GH_PR + r"checkout\b|\bgh(?:\.exe)?\s+co\s+\S|" + GIT + r"(?:fetch|pull|checkout|switch|worktree)\b"
                          + REST + r"\bpull/[^\s/]+/(?:head|merge)\b", re.I)),
    (OPEN, re.compile(GH_PR + r"(?:create|new)\b|\bsprint\.py[\"']?\s+" + REST + r"\bdeliver\b" + REST + r"\s--pr\b", re.I)),
    (FORCE, re.compile(GIT + r"push\b" + REST + r"\s(?:--force\b|--force-with-lease\b|--mirror\b|-[a-z]*f[a-z]*\b|\+\S)", re.I)),
    (PUSH, re.compile(GIT + r"push\b" + REST + r"[\s:/](?:main|master)(?=[\s\"';|&)]|$)", re.I)),
]
ANY_PUSH = re.compile(GIT + r"push\b", re.I)
TOOL_RULES = [(MERGE, re.compile(r"merge", re.I)), (OPEN, re.compile(r"create_pull_request", re.I))]


def uses_devsprinter(cwd: str | None) -> bool:
    start = Path(cwd or os.getcwd())
    return any((folder / sign).is_file() for folder in (start, *start.parents) for sign in SIGNS)


def on_main(cwd: str | None) -> bool:
    return git(cwd or os.getcwd(), "symbolic-ref", "--short", "HEAD") in ("main", "master")


def reason(tool: str, command: str, cwd: str | None = None) -> str | None:
    """Why the person should be asked, or None."""
    if tool in SHELLS:
        # A command may be split over lines with \\ (Bash) or ` (PowerShell)
        text = re.sub(r"[\\`]\r?\n", " ", command)
        why = next((why for why, rx in RULES if rx.search(text)), None)
        return why or (PUSH if ANY_PUSH.search(text) and on_main(cwd) else None)  # plain `git push`
    if tool.startswith("mcp__"):
        return next((why for why, rx in TOOL_RULES if rx.search(tool.rsplit("__", 1)[-1])), None)
    return None


def main() -> None:
    if os.environ.get("DEVSPRINTER_NO_GUARD"):
        return
    payload = json.loads(sys.stdin.buffer.read().decode("utf-8", errors="replace"))
    command = (payload.get("tool_input") or {}).get("command")
    cwd = payload.get("cwd")
    if not uses_devsprinter(cwd):
        return
    why = reason(str(payload.get("tool_name") or ""), command if isinstance(command, str) else "", cwd)
    if why:
        out = {"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "ask",
                                      "permissionDecisionReason": f"Devsprinter: {why}"}}
        sys.stdout.buffer.write(json.dumps(out, ensure_ascii=False).encode("utf-8"))


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:  # never block the agent
        try:
            home().mkdir(parents=True, exist_ok=True)
            with (home() / "errors.log").open("a", encoding="utf-8") as f:
                f.write(f"{datetime.datetime.now().isoformat()} guard: {exc!r}\n")
        except OSError:
            pass
    sys.exit(0)
