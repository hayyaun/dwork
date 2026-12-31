# Dwork Validate for GitHub Actions

Check your workspace configuration during pull requests. This optional composite
action runs the official Dwork CLI's read-only `dwork validate` command for one
or more explicitly named workspace directories. It never runs project commands,
activates a workspace, starts containers, or inspects running workloads.

## Quick start

**Status:** source preview. Marketplace publication and the first hosted workflow
run are pending. Until a standalone action release is published, use the action
directly from the Dwork repository, substituting the actual full commit SHA
containing this integration for `DWORK_COMMIT_SHA` (GitHub doesn't expand variables
in `uses`):

```yaml
name: Validate Dwork configuration
on: [pull_request, push]
permissions:
  contents: read

jobs:
  validate:
    runs-on: ubuntu-24.04
    timeout-minutes: 10
    steps:
      - uses: actions/checkout@11d5960a326750d5838078e36cf38b85af677262 # v4
        with:
          persist-credentials: false
      - uses: hayyaun/dwork/integrations/github-action@DWORK_COMMIT_SHA
```

For a monorepo, pass directories relative to the checkout root:

```yaml
      - uses: hayyaun/dwork/integrations/github-action@DWORK_COMMIT_SHA
        with:
          directories: |
            backend
            web
            tools/local
```

`directories` defaults to `.`. Each named directory must contain a real
`dwork.yml`; missing configs, absolute paths, parent traversal, and symlink
escapes outside the checkout fail. Directories containing spaces are supported.
No shell patterns, arbitrary CLI options, or activation commands are accepted.
All selected workspace validations run and failures make the action fail.
Raw CLI/Compose diagnostics are suppressed by default, so configuration loading
cannot accidentally print file contents into a public job log. Use
`diagnostics: "true"` only for trusted configurations and a suitable log audience,
or run `dwork validate` locally for detailed errors.

## Validation boundary

- Dwork checks syntax, duplicate/unknown keys, supported configuration fields,
  host-service dependency graphs, working-directory references, Compose file
  models and configured Compose-service/health references.
- It does **not** execute terminal or host-service commands, open browsers,
  check service readiness, inspect registry state, inspect container state,
  or verify that an optional display icon exists.
- Compose-enabled projects require a recent Docker Compose v2 CLI with
  `config --no-interpolate --no-env-resolution --format json` support,
  available on standard Ubuntu GitHub-hosted runners. Host-only workspaces
  do not require Docker. A deliberately unavailable Docker endpoint isolates
  the validator from running workloads.
- The validator's environment is isolated. It doesn't inherit job secrets,
  Docker credentials, or Compose selections from your runner, and disables the
  default Compose `.env` file. Projects that rely on `COMPOSE_FILE` in their
  `.env` should declare `compose.files` in `dwork.yml` explicitly. Validation
  is not a guarantee of successful deployment or of environment substitution.
- Compose configuration loading itself can read local files and resolve
  external references; it is **not a sandbox**. Use this on a disposable Linux
  GitHub-hosted runner in ordinary `pull_request` and `push` events, with no
  job secrets and no untrusted code/setup steps before validation. Never use
  `pull_request_target` with an untrusted checkout or a privileged/self-hosted
  runner. See [Compose's trust model](https://docs.docker.com/compose/trust-model/)
  and [GitHub Actions security](https://docs.github.com/en/actions/reference/security/secure-use).
- The trusted release wheel for Dwork 0.7.0 is downloaded from its
  [GitHub release](https://github.com/hayyaun/dwork/releases/tag/v0.7.0), checked
  against a built-in SHA-256, and installed with explicitly pinned PyYAML
  into a temporary venv. No package from the checked-out project is installed.
  The temporary environment is removed on exit. The action sets up Python 3.12 using a pinned setup-python action. The Linux
  runner needs curl, sha256sum, and HTTPS access to GitHub/PyPI.

## Test and publish independently

Run the Python tests from this directory:

```sh
python3 -m unittest discover -s tests -v
```

The tests cover directory checks, injection resistance, exact command and
environment, failure propagation and a real installed Dwork CLI when a trusted
CLI path is supplied:

```sh
DWORK_TEST_EXECUTABLE=/absolute/path/to/dwork python3 -m unittest discover -s tests -v
```

The included standalone workflow calls the composite action with a passing
host-only fixture, a valid Compose fixture and an intentionally invalid service
reference. It verifies that a failure propagates and no configured terminal or
host command executes.

Marketplace publication requires a **separate public repository** (for example,
`hayyaun/dwork-validate-action`) with this directory's contents at its root.
After copying the source with its MIT license and running its standalone
workflow successfully:

1. Confirm the Marketplace action name is available and create the repository's
   first immutable version tag/release (e.g. `v1.0.0`).
2. In GitHub's new-release interface, choose publication to Marketplace,
   agree to the Marketplace terms if required, select categories (e.g. continuous
   integration), and publish the release.
3. Verify the public listing and installation in a separate example repo.
   Replace the source-preview usage instructions with
   `hayyaun/dwork-validate-action@<full release commit SHA>`; immutable commit pins
   are preferable to movable tags.

See [GitHub's Marketplace publication requirements](https://docs.github.com/en/actions/how-tos/create-and-publish-actions/publish-in-github-marketplace).
The action is independently maintained and versions independently of Dwork CLI.
