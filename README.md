# mutmut-toolkit

Small utilities around [mutmut](https://github.com/boxed/mutmut), the mutation-testing tool for Python.

| Command | What it does |
| --- | --- |
| [`mutmut-dashboard`](#mutmut-dashboard-html-report) | Turns mutmut results into an interactive, Stryker-style HTML report, with comparison to a baseline, PR comments and quality gates. Also available as a [GitHub Action](#github-action-mutmut-dashboard). |
| [`mutmut-batch`](#mutmut-batch-one-file-at-a-time) | Runs mutmut one file at a time, so a multi-hour run can be split in batches, resumed after a stop and merged at the end, without rerunning finished files. |

```bash
pip install git+https://github.com/AleTornesello/mutmut-dashboard   # installs both commands

mutmut-batch run --limit 20      # mutate a batch of files (repeat, finished files are skipped)
mutmut-batch merge --report mutation-report
```

## Install

```bash
pip install git+https://github.com/AleTornesello/mutmut-dashboard
```

This installs the `mutmut-dashboard` and `mutmut-batch` commands (Python ≥ 3.10, no runtime dependencies besides mutmut itself for `mutmut-batch`).

## mutmut-dashboard: HTML report

Turn mutmut mutation-testing results into an interactive HTML report, in the spirit of the
[Stryker](https://stryker-mutator.io/) report.

![File view with a surviving mutant opened](docs/file-view.png)

* **One self-contained `index.html`**: no server and no CDN. It works offline and opens straight from a CI artifact.
* **Overview**: a mutation score ring, status breakdown and a file/directory tree with per-file scores.
* **Source view**: syntax-highlighted code with a badge for every mutant and the mutated code highlighted inline. Clicking a badge shows the diff, the
  original → replacement, the covering tests, the duration and copy buttons for `mutmut show / apply / run`.
* **Mutants view**: every mutant in one table, filterable by status, mutator and free text.
* **Extras**: dark mode, keyboard navigation (`j`/`k` next/previous undetected mutant, `/` search, `Esc` close), and deep links to a mutant.
* **Other outputs**: JSON, a [mutation-testing-report-schema](https://github.com/stryker-mutator/mutation-testing-elements/tree/master/packages/report-schema)
  file (works with Stryker's tooling and dashboard) and a Markdown summary for GitHub job summaries or PR comments.
* **Comparison with the main branch**: score change, *new* undetected mutants and fixed ones, tracked even when line numbers shift.
* **PR comment**: the summary is posted on the pull request and updated in place on every push, with links to the mutated lines.
* **Quality gates**: `--break-under 70` fails CI when the score drops below 70%; `--fail-on-new-survivors` fails when a change adds undetected mutants.
* **No runtime dependencies**: only the standard library, Python ≥ 3.10.

![Mutants view](docs/mutants-view.png)

### Usage

Run mutmut as usual, then build the report from the project root:

```bash
mutmut run
mutmut-dashboard --open
```

This reads `./mutants` (left by `mutmut run`) and the original sources, and writes
`mutation-report/index.html`.

```text
mutmut-dashboard [--mutants-dir mutants] [--project-root .]
                 [--results FILE|-] [--cicd-stats FILE]
                 [--baseline FILE] [--baseline-label TEXT]
                 [-o mutation-report/index.html] [--json FILE] [--stryker-json FILE] [--markdown FILE]
                 [--source-url TEMPLATE] [--report-url URL] [--no-html] [--title TEXT] [--open]
                 [--threshold-low 60] [--threshold-high 80] [--break-under SCORE]
                 [--fail-on-new-survivors] [-q]
```

### Inputs

| Input | Detail in the report |
| --- | --- |
| `mutants/` directory (default) | Full: exact locations, diffs, original → replacement, mutator, covering tests, durations, per-file scores. |
| `--results FILE` (text from `mutmut results`) | Mutants grouped by file and function, placed on the function's `def` line when `--project-root` has the sources. No diffs. |
| `--cicd-stats FILE` (from `mutmut export-cicd-stats`) | Overall totals. Combine it with `--results`, because `mutmut results` does not list killed mutants. |

```bash
# Only the text output is available (e.g. downloaded from another job):
mutmut results --all true > results.txt
mutmut-dashboard --results results.txt --cicd-stats mutants/mutmut-cicd-stats.json
# or from a pipe
mutmut results | mutmut-dashboard --results - --cicd-stats mutants/mutmut-cicd-stats.json
```

### Comparing with a baseline

Save the JSON of a reference run (typically the main branch) and pass it as `--baseline` later:

```bash
mutmut-dashboard --json main-report.json             # on main
mutmut-dashboard --baseline main-report.json --baseline-label main \
                 --markdown summary.md --fail-on-new-survivors   # on a branch
```

The report then shows the score change, marks **new** undetected mutants (undetected now,
but detected or missing in the baseline) and lists **fixed** ones (undetected in the baseline,
now killed or removed). Mutant ids such as `x_f__mutmut_3` shift when a function changes, so
mutants are matched on what they change: file, function, original and replacement code.

`--source-url 'https://github.com/OWNER/REPO/blob/SHA/{path}#L{line}'` links every mutant to its line.

### Score

As in Stryker, **mutation score = detected / (detected + undetected)**:

* detected: `killed`, `timeout`, `caught by type check`, `segfault`
* undetected: `survived`, `no tests`
* ignored: `skipped`, `suspicious`, `not checked`, `interrupted`

The *covered code* score leaves out `no tests` mutants.

Exit codes: `0` success, `1` a quality gate failed (`--break-under`, `--fail-on-new-survivors`), `2` invalid input.

## mutmut-batch: one file at a time

On a big code base `mutmut run` can take hours, and every run overwrites the previous
results. `mutmut-batch` runs mutmut **once per source file**, snapshots the result of each
file and remembers it, so you can stop, continue in several batches, retry only what failed,
and merge everything at the end. Files that are done (and whose source did not change) are never
run again.

```bash
mutmut-batch run --limit 20        # batch 1: the first 20 pending files
mutmut-batch run --max-time 2h     # batch 2: start no new file after 2 hours
mutmut-batch run                   # keep going until everything is done
mutmut-batch status                # pending / failed / changed files, score so far
mutmut-batch merge --report mutation-report -- --break-under 70
```

* Files come from mutmut's own config (`source_paths`, `only_mutate`, `do_not_mutate`); narrow them with
  `--source-path`, `--include 'src/billing/*'` and `--exclude`.
* Results live in `.mutmut-batch/` (`state.json`, a snapshot per file, the mutmut log per file). `run` ends by
  rebuilding `.mutmut-batch/merged/mutants`, a regular `mutants/` directory that `mutmut-dashboard --mutants-dir` reads.
  `merge --report DIR` builds the HTML report straight from it; arguments after `--` go to `mutmut-dashboard`.
* Interrupting with Ctrl-C is safe: finished files stay saved. Failed or timed-out files are retried by the next `run`
  (`--only-failed` retries only those, `--file-timeout 30m` kills a stuck file, `--force` reruns everything).
* **Several machines:** `run --shard 1/3` takes a stable third of the files. Copy each `.mutmut-batch/` next to the
  others and run `merge --also-state DIR2 --also-state DIR3`.
* Extra `mutmut run` options: `--mutmut-arg=--max-children=8` (repeatable); `--mutmut-cmd 'python -m mutmut'`.
* A file is rerun when its source changes. Changes to the *tests* are not tracked: use `--force` for that.
* Every `mutmut run` starts with mutmut's clean test run, so each file costs at least one pass of the test suite
  before its own mutants. Mutmut caches its test statistics in `mutants/`, which `mutmut-batch` keeps between files.

## GitHub Action (mutmut-dashboard)

The repository is also a composite action, specific to `mutmut-dashboard`. It builds the report, uploads it as an
artifact, writes a job summary, compares with the default branch, comments on pull
requests and can fail the job:

```yaml
on:
  push:
    branches: [main]     # main runs produce the baseline that PRs are compared with
  pull_request:

permissions:
  contents: read
  actions: read          # download the main-branch report
  pull-requests: write   # PR comment

jobs:
  mutmut:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
      - uses: actions/setup-python@v5
        with: { python-version: "3.12" }
      - run: pip install -e . mutmut pytest
      - run: mutmut run
      - uses: AleTornesello/mutmut-dashboard@main   # pin a tag once one is released
        id: mutation
        with:
          title: My project mutation report
          break-under: "70"              # optional gates (the report is uploaded first)
          fail-on-new-survivors: "true"
      - run: echo "Score ${{ steps.mutation.outputs.score }}% (${{ steps.mutation.outputs.score-delta }})"
```

**How the comparison works:** every run uploads `report.json` in its artifact. On each
run the action finds the newest artifact with the same name uploaded by a run on the
baseline branch of this repository (never a fork's), downloads it and compares. The first
run on a repository, or one after the artifacts expired, simply has nothing to compare
with. Use `baseline-file` to provide the baseline yourself (e.g. from a cache).

**The PR comment** is identified by a hidden marker based on `artifact-name`, so each push
updates the same comment instead of adding a new one. Pull requests from forks get a
read-only token: the comment is then skipped with a warning and the job summary still
has everything.

| Input | Default | |
| --- | --- | --- |
| `mutants-dir` | `mutants` | directory left by `mutmut run` |
| `project-root` | `.` | where the original sources live |
| `results-file` / `cicd-stats` | | alternative inputs (see above) |
| `output-dir` | `mutation-report` | |
| `title` | `Mutation testing report` | |
| `threshold-low` / `threshold-high` | `60` / `80` | colour thresholds |
| `break-under` | | fail below this score |
| `upload-artifact` / `artifact-name` / `retention-days` | `true` / `mutation-report` / repo default | |
| `job-summary` | `true` | Markdown summary on the run page |
| `compare` | `true` | compare with the latest report of `baseline-branch` |
| `baseline-branch` | default branch | |
| `baseline-file` / `baseline-label` | | use your own baseline JSON / name it |
| `pr-comment` | `true` | post or update the summary on the pull request |
| `fail-on-new-survivors` | `false` | fail when the change adds undetected mutants |
| `source-links` | `true` | link mutants to their line on GitHub |
| `github-token` | `github.token` | to download the baseline and comment |
| `python-version` | | set up a specific Python first |

Outputs: `score`, `total`, `survived`, `score-delta`, `new-undetected`, `fixed`, `baseline-label`,
`report-path`, `markdown-path`, `artifact-url`.

The artifact contains `index.html`, `report.json`, `mutation-testing-report.json`
(Stryker schema) and `summary.md`.

See [`.github/workflows/mutation-report.yml`](.github/workflows/mutation-report.yml) for a
complete workflow that runs on the [example project](examples/calculator).

## Development

```bash
pip install -e ".[dev]"
pytest
```

`tests/fixtures/mutmut3` holds real output of mutmut 3.10 for the example project.
