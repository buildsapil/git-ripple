# git-ripple

Keep a chain of stacked branches up to date by **merging**. No rebase, no force-push.

```
main ── p1 ── p2 ── p3
  │
  └─ someone merges a fix into main

$ git ripple --push

main ──► p1 ──► p2 ──► p3      each branch now contains the one above it
```

## Why I wrote this

At work I split big tickets into stacked pull requests: `p1` is based on `main`, `p2` on `p1`, and so on. Every time `main` moved, or a reviewer asked for a change on `p2`, I had to walk down the chain by hand: switch, merge, switch, merge, push, and hope I didn't skip one.

Most stacking tools (including GitHub's own `gh stack`) do this by rebasing. That rewrites commits and needs a force-push, which I didn't want on shared branches. I wanted the boring version: plain merges, in order, stopping the moment anything looks wrong.

So `git ripple` does exactly what you would do by hand, and nothing else.

## What it does

For each branch, top to bottom:

1. merge `origin/<branch>`, so commits already on GitHub are never lost
2. merge the parent (`main` for the first branch, the previous branch after that)

Then it checks that every branch really contains its parent. With `--push` it pushes each branch, fetches again, and checks the same thing on the remote.

It refuses to start if any involved working tree has uncommitted changes. If a merge conflicts, it stops right there and prints what to run next.

## Install

Needs Python 3.9+ and git. No other dependencies.

```bash
uv tool install git+https://github.com/buildsapil/git-ripple
# or
pipx install git+https://github.com/buildsapil/git-ripple
```

Because the command is called `git-ripple`, git picks it up as `git ripple`.

## Describe your stack

One small JSON file per stack, in `~/.config/git-ripple/`:

```json
{
  "name": "cart",
  "repo": "~/code/shop",
  "trunk": "origin/main",
  "branches": ["add-cart-model", "cart-api", "cart-page"]
}
```

List branches from parent to child. `trunk` defaults to `origin/main`. There is a copy in [`examples/cart.json`](examples/cart.json).

## Use it

```bash
git ripple --list          # show the stack
git ripple --verify        # check each branch contains its parent, change nothing
git ripple                 # sync locally
git ripple --push          # sync, then push every branch
git ripple --from cart-api # start part-way down the stack
git ripple -h              # all options (git turns --help into a man page lookup)
```

With one stack configured you can leave the name out. With several, name it: `git ripple cart --push`. A path to any JSON file works too.

A real run, after a teammate pushed a fix to `main` (trimmed):

```
Syncing stack: cart
Trunk: origin/main

== add-cart-model (in shop) ==
$ (shop) git merge --no-edit origin/add-cart-model
Already up to date.
$ (shop) git merge --no-edit origin/main
Merge made by the 'ort' strategy.

== cart-api (in shop) ==
$ (shop) git merge --no-edit origin/cart-api
Already up to date.
$ (shop) git merge --no-edit add-cart-model
Merge made by the 'ort' strategy.

== cart-page (in shop) ==
...
Verifying local ancestry...
  OK: add-cart-model -> cart-api
  OK: cart-api -> cart-page

Done.
```

## When there is a conflict

Say `p1` changed a line that `p2` also changed. The run stops on `p2`:

```
Conflict or merge failure while merging p1 into p2.

Resolve it:
  cd ~/code/shop
  git status
  git add <resolved-files>
  git commit

Then continue:
  git ripple --from p3
```

Fix it on `p2`, commit, and run the line it gave you. Branches below the conflict are not touched until you do.

## A review fix on a middle branch

Commit and push the fix on that branch as usual, then carry it down:

```bash
git ripple --from p4 --push
```

Branches above it don't need to change.

## Worktrees

If a branch is checked out in another worktree (`git worktree add`), it is merged right there instead of being switched to. Branches not checked out anywhere are switched to in the repo from the config, so that checkout can end up on a different branch after a run.

## Limits

- The remote must be called `origin`.
- It does not change pull request bases on GitHub. Set those once when you open the PRs.
- A tag with the same name as a branch can confuse the merge and the checks. Avoid that.

## Development

```bash
uv sync
uv run pytest
uv run ruff check .
```

The tests build real throwaway repositories (a bare remote, your clone, a teammate's clone) and run the tool against them, including conflicts, worktrees and pushes.

## License

MIT
