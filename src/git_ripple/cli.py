"""Keep a chain of stacked branches up to date by merging.

Each branch gets its own remote copy merged in first, then its parent.
Nothing is rebased and nothing is force-pushed. Any conflict stops the run
and prints the exact command to carry on once it is resolved.
"""

import argparse
import json
import os
import shlex
import subprocess
import sys
from pathlib import Path

from git_ripple import __version__


class RippleError(Exception):
    pass


def config_dir():
    base = os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config"
    return Path(base) / "git-ripple"


def run(workdir, args, *, check=True, capture=False):
    cmd = ["git", *args]
    if capture:
        result = subprocess.run(
            cmd,
            cwd=workdir,
            text=True,
            capture_output=True,
        )
    else:
        print(f"$ ({Path(workdir).name}) {' '.join(cmd)}", flush=True)
        result = subprocess.run(cmd, cwd=workdir, text=True)

    if check and result.returncode != 0:
        raise subprocess.CalledProcessError(result.returncode, cmd)

    return result


def output(workdir, args):
    result = run(workdir, args, capture=True)
    return result.stdout.strip()


def resolve_config_path(stack):
    """Turn the optional `stack` argument into a config file path.

    A path to a file is used as is. A bare name means <config dir>/<name>.json.
    With no argument, the only config in the config dir is used.
    """
    directory = config_dir()

    if stack:
        path = Path(stack).expanduser()
        if path.is_file() or path.suffix == ".json" or os.sep in stack:
            return path
        return directory / f"{stack}.json"

    found = sorted(directory.glob("*.json")) if directory.is_dir() else []
    if len(found) == 1:
        return found[0]
    if not found:
        raise RippleError(
            f"No stack config found in {directory}\nCreate one (see README), or pass a config path."
        )
    names = "\n  ".join(path.stem for path in found)
    raise RippleError(f"Several stacks found; name the one to use:\n  {names}")


def load_config(path):
    try:
        with open(path, encoding="utf-8") as f:
            config = json.load(f)
    except FileNotFoundError as exc:
        raise RippleError(f"Config file not found: {path}") from exc
    except json.JSONDecodeError as exc:
        raise RippleError(f"Invalid JSON in {path}: {exc}") from exc

    repo_value = config.get("repo")
    trunk = config.get("trunk", "origin/main")
    branches = config.get("branches", [])

    if not isinstance(repo_value, str) or not repo_value:
        raise RippleError("Config must include repo")
    repo = Path(repo_value).expanduser()
    if not (repo / ".git").exists():
        raise RippleError(f"Repo does not look like a Git checkout: {repo}")
    if not isinstance(branches, list) or len(branches) < 1:
        raise RippleError("Config must include at least one branch")
    if any(not isinstance(branch, str) or not branch for branch in branches):
        raise RippleError("Every branch must be a non-empty string")

    return {
        "name": config.get("name", path.stem),
        "repo": repo,
        "trunk": trunk,
        "branches": branches,
    }


def ensure_clean(workdir):
    status = output(workdir, ["status", "--porcelain", "--untracked-files=normal"])
    if status:
        raise RippleError(
            f"Worktree is not clean: {workdir}\n"
            "Commit, stash, or discard local changes there before syncing."
        )


def checked_out_branches(repo):
    text = output(repo, ["worktree", "list", "--porcelain"])
    mapping = {}
    workdir = None
    for line in text.splitlines():
        if line.startswith("worktree "):
            workdir = Path(line[len("worktree ") :])
        elif line.startswith("branch refs/heads/"):
            mapping[line[len("branch refs/heads/") :]] = workdir
    return mapping


def locate_branch(repo, branch):
    workdir = checked_out_branches(repo).get(branch)
    if workdir is not None and not workdir.is_dir():
        raise RippleError(
            f"{branch} is checked out in a worktree folder that is missing: {workdir}\n"
            "Run `git worktree prune` and retry."
        )
    return workdir


def involved_workdirs(repo, branches):
    workdirs = []
    for branch in branches:
        workdir = locate_branch(repo, branch) or repo
        if workdir not in workdirs:
            workdirs.append(workdir)
    return workdirs


def remote_branch(branch):
    return f"origin/{branch}"


def resume_command(stack_arg, branch, push):
    parts = ["git", "ripple"]
    if stack_arg:
        parts.append(shlex.quote(stack_arg))
    parts += ["--from", shlex.quote(branch)]
    if push:
        parts.append("--push")
    return " ".join(parts)


def merge(workdir, source, target, stack_arg, push, next_branch=None):
    try:
        run(workdir, ["merge", "--no-edit", source])
    except subprocess.CalledProcessError:
        print("", file=sys.stderr)
        print(f"Conflict or merge failure while merging {source} into {target}.", file=sys.stderr)
        print("", file=sys.stderr)
        print("Resolve it:", file=sys.stderr)
        print(f"  cd {shlex.quote(str(workdir))}", file=sys.stderr)
        print("  git status", file=sys.stderr)
        print("  git add <resolved-files>", file=sys.stderr)
        print("  git commit", file=sys.stderr)
        if next_branch:
            print("", file=sys.stderr)
            print("Then continue:", file=sys.stderr)
            print(f"  {resume_command(stack_arg, next_branch, push)}", file=sys.stderr)
        raise


def branch_exists(repo, branch):
    result = run(repo, ["rev-parse", "--verify", "--quiet", branch], check=False, capture=True)
    return result.returncode == 0


def ensure_branches_exist(repo, branches):
    missing = [branch for branch in branches if not branch_exists(repo, branch)]
    if missing:
        joined = "\n  ".join(missing)
        raise RippleError(f"Missing local branch(es):\n  {joined}")


def verify_ancestry(repo, branches, *, refs_label="local"):
    print(f"Verifying {refs_label} ancestry...")
    ok = True
    for parent, child in zip(branches, branches[1:]):
        result = run(
            repo, ["merge-base", "--is-ancestor", parent, child], check=False, capture=True
        )
        if result.returncode == 0:
            print(f"  OK: {parent} -> {child}")
        else:
            print(f"  FAIL: {parent} is not an ancestor of {child}", file=sys.stderr)
            ok = False
    if not ok:
        raise RippleError("Stack ancestry verification failed")


def sync(config, stack_arg, *, push=False, start_from=None):
    repo = config["repo"]
    trunk = config["trunk"]
    branches = config["branches"]

    ensure_branches_exist(repo, branches)

    if start_from is not None and start_from not in branches:
        raise RippleError(f"--from branch is not in the stack: {start_from}")

    start_index = branches.index(start_from) if start_from else 0

    print(f"Syncing stack: {config['name']}")
    print(f"Repo: {repo}")
    print(f"Trunk: {trunk}")
    print("")

    # All branches, not just the ones being synced: earlier branches are still
    # merged as parents, so a half-resolved conflict in their worktree must stop
    # a --from resume up front.
    for workdir in involved_workdirs(repo, branches):
        ensure_clean(workdir)

    run(repo, ["fetch", "origin"])

    for index in range(start_index, len(branches)):
        branch = branches[index]
        parent = trunk if index == 0 else branches[index - 1]
        next_branch = branches[index + 1] if index + 1 < len(branches) else None

        # Re-locate on every pass: switching the main checkout below can change
        # which folder holds a branch that comes later in the stack.
        workdir = locate_branch(repo, branch)

        print("")
        if workdir is None:
            workdir = repo
            print(f"== {branch} (in {workdir}) ==")
            run(repo, ["switch", branch])
        else:
            print(f"== {branch} (in {workdir}) ==")
        ensure_clean(workdir)

        remote = remote_branch(branch)
        if branch_exists(repo, remote):
            merge(workdir, remote, branch, stack_arg, push, next_branch=branch)
        else:
            print(f"Skipping remote merge; {remote} does not exist.")

        merge(workdir, parent, branch, stack_arg, push, next_branch=next_branch)
        ensure_clean(workdir)

    verify_ancestry(repo, branches)

    if push:
        print("")
        print("Pushing parent-to-child...")
        for branch in branches:
            run(repo, ["push", "origin", branch])

        print("")
        run(repo, ["fetch", "origin"])
        remote_refs = [remote_branch(branch) for branch in branches]
        verify_ancestry(repo, remote_refs, refs_label="remote")

    print("")
    print("Done.")


def list_stack(config):
    print(f"{config['name']}")
    print(f"repo: {config['repo']}")
    print(f"trunk: {config['trunk']}")
    print("branches:")
    for index, branch in enumerate(config["branches"], start=1):
        print(f"  {index}. {branch}")


def parse_args(argv):
    parser = argparse.ArgumentParser(
        prog="git ripple",
        description="Keep a chain of stacked branches up to date by merging. "
        "No rebase, no force-push.",
    )
    parser.add_argument(
        "stack",
        nargs="?",
        help=f"Stack name (a JSON file in {config_dir()}) or a path to a config file. "
        "Can be left out when only one stack is configured.",
    )
    parser.add_argument(
        "--push",
        action="store_true",
        help="Push each branch to origin after the local sync succeeds.",
    )
    parser.add_argument(
        "--verify",
        action="store_true",
        help="Only check that each branch contains its parent; do not fetch, merge, or push.",
    )
    parser.add_argument(
        "--list",
        action="store_true",
        help="Print the configured stack and exit.",
    )
    parser.add_argument(
        "--from",
        dest="start_from",
        metavar="BRANCH",
        help="Start syncing from this branch in the stack.",
    )
    parser.add_argument("--version", action="version", version=f"git-ripple {__version__}")
    return parser.parse_args(argv)


def main(argv=None):
    args = parse_args(argv)

    try:
        config = load_config(resolve_config_path(args.stack))
        if args.list:
            list_stack(config)
            return 0
        if args.verify:
            verify_ancestry(config["repo"], config["branches"])
            return 0
        sync(config, args.stack, push=args.push, start_from=args.start_from)
        return 0
    except RippleError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    except subprocess.CalledProcessError as exc:
        print(f"error: command failed: {' '.join(exc.cmd)}", file=sys.stderr)
        return exc.returncode


if __name__ == "__main__":
    raise SystemExit(main())
