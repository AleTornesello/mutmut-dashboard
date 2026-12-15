# mutmut-dashboard

Turn [mutmut](https://github.com/boxed/mutmut) mutation-testing results into an
interactive HTML report, in the spirit of the [Stryker](https://stryker-mutator.io/) report.

![File view with a surviving mutant opened](docs/file-view.png)

* **One self-contained `index.html`**: no server and no CDN. It works offline and opens straight from a CI artifact.
* **Overview**: a mutation score ring, status breakdown and a file/directory tree with per-file scores.
* **Source view**: syntax-highlighted code with a badge for every mutant and the mutated code highlighted inline. Clicking a badge shows the diff, the
  original → replacement, the covering tests, the duration and copy buttons for `mutmut show / apply / run`.
* **Mutants view**: every mutant in one table, filterable by status, mutator and free text.
* **Extras**: dark mode, keyboard navigation (`j`/`k` next/previous undetected mutant, `/` search, `Esc` close), and deep links to a mutant.
* **Other outputs**: JSON, a [mutation-testing-report-schema](https://github.com/stryker-mutator/mutation-testing-elements/tree/master/packages/report-schema)
  file (works with Stryker's tooling and dashboard) and a Markdown summary for GitHub job summaries or PR comments.
* **Quality gate**: `--break-under 70` fails CI when the score drops below 70%.
* **No runtime dependencies**: only the standard library, Python ≥ 3.10.

![Mutants view](docs/mutants-view.png)

## Install

```bash
pip install git+https://github.com/AleTornesello/mutmut-dashboard
```

## Usage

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
                 [-o mutation-report/index.html] [--json FILE] [--stryker-json FILE] [--markdown FILE]
                 [--no-html] [--title TEXT] [--open]
                 [--threshold-low 60] [--threshold-high 80] [--break-under SCORE] [-q]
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

### Score

As in Stryker, **mutation score = detected / (detected + undetected)**:

* detected: `killed`, `timeout`, `caught by type check`, `segfault`
* undetected: `survived`, `no tests`
* ignored: `skipped`, `suspicious`, `not checked`, `interrupted`

The *covered code* score leaves out `no tests` mutants.

Exit codes: `0` success, `1` score below `--break-under`, `2` invalid input.

## GitHub Action

The repository is also a composite action. It builds the report, uploads it as an
artifact, writes a job summary with a link to the artifact and can fail the job
below a score:

```yaml
- run: pip install -e . mutmut pytest
- run: mutmut run
- uses: AleTornesello/mutmut-dashboard@main   # pin a tag once one is released
  id: mutation
  with:
    title: My project mutation report
    break-under: "70"          # optional quality gate (the report is uploaded first)
- run: echo "Score ${{ steps.mutation.outputs.score }}%"
```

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
| `python-version` | | set up a specific Python first |

Outputs: `score`, `total`, `survived`, `report-path`, `markdown-path`, `artifact-url`.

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
