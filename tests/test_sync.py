from pathlib import Path

from conftest import commit, contains, git

from git_ripple.cli import main


def teammate_pushes(stack, branch, filename, content):
    git(stack.teammate, "fetch", "-q", "origin")
    git(stack.teammate, "switch", "-q", "-C", branch, f"origin/{branch}")
    sha = commit(stack.teammate, filename, content, f"Teammate change on {branch}")
    git(stack.teammate, "push", "-q", "origin", branch)
    return sha


def test_list_prints_the_stack(stack, capsys):
    assert main(["--list"]) == 0
    out = capsys.readouterr().out
    assert "1. p1" in out
    assert "3. p3" in out
    assert "trunk: origin/main" in out


def test_verify_passes_on_a_fresh_stack(stack):
    assert main(["--verify"]) == 0


def test_verify_fails_when_a_child_is_missing_its_parent(stack, capsys):
    git(stack.work, "switch", "-q", "p1")
    commit(stack.work, "late.txt", "late\n", "Late fix on p1")
    git(stack.work, "switch", "-q", "main")

    assert main(["--verify"]) == 1
    assert "p1 is not an ancestor of p2" in capsys.readouterr().err


def test_sync_carries_a_trunk_change_down_the_whole_stack(stack):
    new_main = teammate_pushes(stack, "main", "trunk.txt", "trunk\n")

    assert main([]) == 0

    for branch in stack.branches:
        assert contains(stack.work, new_main, branch)
    assert contains(stack.work, "p1", "p2")
    assert contains(stack.work, "p2", "p3")


def test_branch_checks_stay_out_of_the_output(stack, capfd):
    assert main([]) == 0
    out = capfd.readouterr().out
    assert "rev-parse" not in out
    assert git(stack.work, "rev-parse", "p1") not in out


def test_sync_keeps_commits_already_pushed_to_a_branch(stack):
    pushed = teammate_pushes(stack, "p2", "review.txt", "review fix\n")

    assert main([]) == 0

    assert contains(stack.work, pushed, "p2")
    assert contains(stack.work, pushed, "p3")
    assert not contains(stack.work, pushed, "p1")


def test_conflict_stops_the_run_and_prints_how_to_resume(stack, capsys):
    git(stack.work, "switch", "-q", "p2")
    commit(stack.work, "app.txt", "line one\nchanged on p2\n", "p2 edits line two")
    git(stack.work, "switch", "-q", "p1")
    commit(stack.work, "app.txt", "line one\nchanged on p1\n", "p1 edits line two")
    git(stack.work, "switch", "-q", "main")
    p3_before = git(stack.work, "rev-parse", "p3")

    assert main([]) != 0

    err = capsys.readouterr().err
    assert "while merging p1 into p2" in err
    assert "git ripple --from p3" in err
    assert git(stack.work, "rev-parse", "p3") == p3_before

    Path(stack.work, "app.txt").write_text("line one\nchanged on both\n")
    git(stack.work, "add", "app.txt")
    git(stack.work, "commit", "-q", "--no-edit")

    assert main(["--from", "p3"]) == 0
    assert contains(stack.work, "p1", "p2")
    assert contains(stack.work, "p2", "p3")


def test_resume_hint_names_the_stack_when_one_was_given(stack, capsys):
    stack.write_config(name="other")
    git(stack.work, "switch", "-q", "p2")
    commit(stack.work, "app.txt", "line one\nchanged on p2\n", "p2 edits line two")
    git(stack.work, "switch", "-q", "p1")
    commit(stack.work, "app.txt", "line one\nchanged on p1\n", "p1 edits line two")

    assert main(["other", "--push"]) != 0
    assert "git ripple other --from p3 --push" in capsys.readouterr().err


def test_refuses_to_start_with_local_changes(stack, capsys):
    Path(stack.work, "scratch.txt").write_text("not committed\n")
    head_before = git(stack.work, "rev-parse", "p1")

    assert main([]) == 1

    assert "not clean" in capsys.readouterr().err
    assert git(stack.work, "rev-parse", "p1") == head_before


def test_branch_in_a_linked_worktree_is_merged_in_place(stack):
    worktree = stack.work.parent / "wt-p2"
    git(stack.work, "worktree", "add", "-q", str(worktree), "p2")
    new_main = teammate_pushes(stack, "main", "trunk.txt", "trunk\n")

    assert main([]) == 0

    assert git(worktree, "branch", "--show-current") == "p2"
    assert contains(worktree, new_main, "HEAD")
    assert contains(stack.work, new_main, "p3")


def test_push_updates_every_branch_on_the_remote(stack):
    new_main = teammate_pushes(stack, "main", "trunk.txt", "trunk\n")

    assert main(["--push"]) == 0

    git(stack.teammate, "fetch", "-q", "origin")
    for branch in stack.branches:
        assert contains(stack.teammate, new_main, f"origin/{branch}")
    assert contains(stack.teammate, "origin/p2", "origin/p3")


def test_without_push_the_remote_is_untouched(stack):
    remote_p3 = git(stack.remote, "rev-parse", "p3")
    teammate_pushes(stack, "main", "trunk.txt", "trunk\n")

    assert main([]) == 0

    assert git(stack.remote, "rev-parse", "p3") == remote_p3


def test_missing_branch_is_reported(stack, capsys):
    stack.write_config(branches=["p1", "p9"])
    assert main([]) == 1
    assert "Missing local branch" in capsys.readouterr().err


def test_from_must_name_a_branch_in_the_stack(stack, capsys):
    assert main(["--from", "nope"]) == 1
    assert "not in the stack: nope" in capsys.readouterr().err
