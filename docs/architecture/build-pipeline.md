# Build & Test Pipeline

How pull requests and pushes to `main` decide what to build and test. The pipeline is change-driven: a PR only runs jobs for the apps it actually touches.

## Images and Test Projects

An **image** is built for each Docker Compose service that declares a `build:` section. Services are read from every stack's `docker-compose.yml` (`stacks/*/` and `stacks/apps/*/`) that git can see; a service that pulls a stock image (e.g. `postgres`) is never built here.

Each built service declares which files its image depends on with an `x-homelab.watch` list, defaulting to its own stack directory. In a glob, `*` stays inside one directory and `**` spans any number:

```yaml
services:
  fiber:
    build: ...
    x-homelab:
      watch:
        - "stacks/apps/fiber/**"
```

A **test project** is any directory with a `pyproject.toml`, `package.json` or `ansible.cfg` and tests, or with bats files in a `tests/<tier>/` dir. Ansible's tests are playbooks: each `tests/<tier>/test-*.yml` runs with `ansible-playbook` against that tier's inventory, `tests/<tier>/inventory/`. Its integration and e2e tiers use the local Docker daemon's Swarm, which they start themselves on a CI runner. Most sit inside an image's build context; some, such as `tools/ci`, build no image at all. Tests that span a stack's projects, such as DiskTracker's browser tests, belong to a project at the stack's root.

Bash has no manifest, so a project's bats files mark it: `bats` runs each `tests/<tier>/` that holds `*.bats` files. A bats file anywhere else would never run, so the pre-commit check `bats-in-a-tier` rejects it.

## Change Detection

The `detect` job hands the PR's base commit to `tools/ci` as `--since`, and git works out what changed:

- `ci affected --since BASE` prints the build matrix: every image whose `watch` globs a changed file matches. Matching is many-to-many, so one shared file (e.g. `images/devbox/Dockerfile`) can flag several images; an image built for two services is built once.
- `ci test --since BASE --list` prints the test matrix: every project whose folder holds a changed file. A change in a nested project also runs the projects around it (a `backend/` change runs `backend` and the stack-root project), but not its siblings. A change outside every project, such as a Dockerfile or compose file, builds its image without running tests.
- A changed file matching an `--all-if-changed GLOB` selects **everything** on both commands. The workflow passes `.github/workflows/build.yml` (see [Pipeline Changes Rebuild Everything](#pipeline-changes-rebuild-everything)).
- No base commit, the null SHA of a branch's first push, or a commit git cannot find also selects everything.
- If nothing is affected, the matrices are empty and no test or build jobs run.

The E2E workflow selects its suites the same way, `ci test --tier e2e --since BASE --all-if-changed .github/workflows/e2e.yml --list`, and runs each one on its own runner: some change the machine they run on, such as Ansible's idempotence test, which converges the runner with `bootstrap.yml` twice.

## Job Flow

```mermaid
graph LR
    detect["detect<br/>affected images and projects"] --> test["test (matrix)<br/>one job per test project"]
    test --> tgate["Test gate"]
    test --> build["build (matrix)<br/>one job per image"]
    build --> bgate["Build gate"]
```

- **`test`** — one job per selected test project; runs its `unit` and `integration` suites via `ci test`. The heavier e2e tier runs separately (`e2e.yml`).
- **`build`** — one job per affected image; builds it. It `needs` `test`, so an image is never built when its tests fail. On a pull request the image is built but not pushed; on `main` it is pushed as `:latest` and retagged with the commit `:<sha>`.
- **`Test gate` / `Build gate`** — always-run roll-ups that fail if any matrix job failed. These are the checks branch protection requires: the matrices themselves cannot be required, because a PR that touches no image or test project produces an empty matrix that never reports.

Images are pinned to a released version for deployment, not `:latest`. Promoting `:latest` to a version tag happens in the separate release workflow (`release.yml`).

## Pipeline Changes Rebuild Everything

The workflow passes `--all-if-changed .github/workflows/build.yml` to `ci affected` and `ci test --list`, so a PR that changes the pipeline re-runs **every** test project and image build. It holds the steps every app runs through, so a broken edit should be caught against all of them before it merges, not by the next unrelated PR.

A change to `tools/ci/**` runs only the `tools/ci` suite: its integration tests cover change detection end to end. `ci check-stacks`, run on every commit, fails if an image's Dockerfile is not in the commit, so a moved or deleted build context is caught before CI. Everyday app PRs stay narrow — only the touched app runs.
