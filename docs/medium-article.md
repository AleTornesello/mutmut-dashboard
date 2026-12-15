# Your Tests Pass. Do They Catch Bugs? Mutation Testing in Python with mutmut and mutmut-dashboard

*AI assistants can write your code and its tests. Mutation testing checks whether those tests would catch a bug.*

---

Picture a pull request. The CI is green, coverage is 100%, and the diff looks tidy. An AI assistant wrote half of it, tests included. You approve it.

Two weeks later a boundary bug reaches production. The line that broke was covered, because a test ran it. No test checked its result.

Coverage tells you which lines your tests **run**. It does not tell you which lines your tests **check**. Mutation testing measures that.

In this article we will cover:

1. What mutation testing is, briefly
2. Why it matters more now that AI writes code and tests
3. What **mutmut** is and how to set it up in a Python project
4. How to turn mutmut's results into an interactive report, a PR comment and a CI gate with **[mutmut-dashboard](https://github.com/AleTornesello/mutmut-dashboard)**

> 🔗 **Project:** [github.com/AleTornesello/mutmut-dashboard](https://github.com/AleTornesello/mutmut-dashboard)

---

## 1. What is mutation testing?

The idea is simple: **put small bugs into your code on purpose and check whether your tests notice.**

A mutation testing tool takes your source code and makes many slightly changed copies of it, called **mutants**. Each mutant has one small change:

- `<` becomes `<=`
- `+` becomes `-`
- `True` becomes `False`
- `return x` becomes `return None`
- `"bad"` becomes `"XXbadXX"`

The tool runs your test suite against every mutant:

- If at least one test **fails**, the mutant is **killed** 🎉. Your tests noticed the bug.
- If every test still **passes**, the mutant **survived** 🙁. Your code could contain that bug and the suite would stay green.

The headline number is the **mutation score**:

```
mutation score = killed mutants / (killed + surviving mutants)
```

Here is a concrete example:

```python
def clamp(x, lo=0, hi=10):
    if x < lo:
        return lo
    if x > hi:
        return hi
    return x


def test_clamp():
    assert clamp(-5) == 0
    assert clamp(5) == 5
```

Coverage reports only one line of `clamp` as not run (`return hi`). Now mutate the code:

```diff
-def clamp(x, lo=0, hi=10):
+def clamp(x, lo=0, hi=11):
```

`test_clamp` still passes, so the mutant survives. No test checks what happens above `hi`. A single assertion such as `assert clamp(11) == 10` would catch it.

Each surviving mutant is a **missing test**, together with the exact input that would expose the gap.

---

## 2. Why mutation testing matters with AI-assisted development

Mutation testing has existed since the 1970s. For most of that time it was seen as expensive and academic. Two things have changed: computers are fast enough to run it, and more and more code and tests are now written by AI.

### Tests written by the same model as the code

When you ask an assistant to "implement this and add tests", the same model writes the implementation and the tests that check it. The tests tend to mirror the implementation. They show what the code *does* rather than what it *should* do. Typical problems:

- **Tests that run code without checking it.** The test calls the function, perhaps asserts that the result is not `None`, and finishes. Coverage goes up, but nothing is verified.
- **Only the happy path.** `clamp(5) == 5` gets tested. The edge at `lo`, the edge at `hi` and negative values often don't.
- **Assertions copied from the output.** The model runs the code, sees the output and asserts exactly that. If the code was wrong, the test now locks the bug in.

All of these give 100% line coverage, so coverage can't tell them apart from good tests. Mutation testing can.

### An objective measure of test quality

Reviewing AI-generated tests carefully is slow, and reviewers get tired. Mutation testing gives you a **mechanical, reproducible measure** that doesn't depend on the reviewer:

> "This PR adds 40 lines and 3 new surviving mutants on lines 12, 18 and 31."

That is something you can act on. It also changes the review question from "do these tests look right?" to "why does this mutant survive?", which is much faster to answer.

### A feedback loop for coding agents

Surviving mutants also work well as **instructions for an agent**. A surviving mutant is a short, precise piece of feedback:

```diff
 def deposit(self, amount):
-    if amount <= 0:
+    if amount <= 1:
         raise ValueError("bad")
```

Give that diff to an assistant with "write a test that fails on this mutant" and you get a test aimed at the gap, instead of another generic test.

This gives a simple loop that works the same for people and for agents:

1. Write or generate code and tests
2. Run mutation testing
3. Feed the surviving mutants back as test tasks
4. Repeat until the remaining mutants are either killed or accepted on purpose

### A gate on what gets merged

When a large part of the code arriving in PRs was written by AI, you need CI gates that don't depend on how good the generated tests look. A rule like **"this PR must not add surviving mutants"** is cheap to enforce, hard to game and easy to explain. We set it up in section 4.

---

## 3. mutmut: mutation testing for Python

[mutmut](https://github.com/boxed/mutmut) is the most widely used mutation testing tool for Python. It is designed to be easy to adopt:

- It runs your **existing pytest suite**. You don't need special tests.
- For each mutant it only runs the tests that call the mutated function, which keeps it fast.
- It runs mutants in parallel and remembers results, so later runs only re-check what changed.
- It has a terminal UI (`mutmut browse`) for exploring the results.

The examples below use **mutmut 3.x** (3.10 at the time of writing).

### Installing mutmut

```bash
pip install mutmut pytest
```

### Configuring it

mutmut reads its settings from `pyproject.toml` (or `setup.cfg`). For a typical `src/` layout:

```toml
[tool.mutmut]
source_paths = ["src/"]          # what to mutate

[tool.pytest.ini_options]
pythonpath = ["src"]             # so the tests can import your package
```

Other useful options:

| Option | What it does |
| --- | --- |
| `source_paths` | Directories or files to mutate |
| `tests_dir` | Where your tests live, if mutmut can't find them |
| `do_not_mutate` | Glob patterns of files to skip (generated code, migrations…) |
| `also_copy` | Extra files or directories the tests need at runtime |
| `debug` | Verbose output when something doesn't work |

To exclude a single line from mutation, add a `# pragma: no mutate` comment to it.

### Running it

From the project root:

```bash
mutmut run
```

mutmut first runs your test suite without changes (it must pass), then works through the mutants with a live counter:

```
⠴ 20/20  🎉 5 🫥 6  ⏰ 0  🤔 0  🙁 9  🔇 0  🧙 0
```

| Emoji | Status | Meaning |
| --- | --- | --- |
| 🎉 | killed | a test failed: good |
| 🙁 | survived | all tests passed: a gap |
| 🫥 | no tests | no test runs this code at all |
| ⏰ | timeout | the mutant made the code hang (counts as caught) |
| 🤔 | suspicious | the run was much slower than usual |
| 🔇 | skipped | not run |
| 🧙 | caught by type check | your type checker rejected the mutant |

On CI, or on large projects, limit the number of parallel workers with `mutmut run --max-children 4`.

### Reading the results

List the mutants that weren't killed:

```bash
mutmut results
```

```
    calc.ops.x_clamp__mutmut_3: survived
    calc.ops.x_greet__mutmut_1: no tests
    calc.ops.xǁAccountǁdeposit__mutmut_2: survived
    ...
```

Show the change behind a mutant:

```bash
mutmut show calc.ops.x_clamp__mutmut_3
```

```diff
 def clamp(x, lo=0, hi=10):
-    if x < lo:
+    if x <= lo:
         return lo
```

Other useful commands:

```bash
mutmut browse                     # interactive terminal UI
mutmut apply <mutant-name>        # write the mutant into your source code to debug it
mutmut run <mutant-name>          # re-test a single mutant after adding a test
mutmut export-cicd-stats          # totals as JSON, for CI
```

> ⚠️ `mutmut apply` changes your working tree. Commit or stash first, and revert with `git checkout` afterwards.

### Not every surviving mutant is a bug

Look at the `clamp` mutant above again: `x < lo` → `x <= lo`. When `x == lo`, the original returns `x` and the mutant returns `lo`, which is the same value. No test can tell the two apart. This is an **equivalent mutant**, and the right response is to accept it (or mark the line with `# pragma: no mutate`), not to write a strange test for it.

Error messages are another common case. `ValueError("bad")` → `ValueError("XXbadXX")` survives unless your test checks the message with `pytest.raises(ValueError, match="bad")`. Whether that matters is your decision: sometimes the message is part of your API, sometimes it isn't.

So **don't aim for 100%.** Aim to understand every surviving mutant and decide what to do with it.

---

## 4. From terminal output to a dashboard: mutmut-dashboard

mutmut's terminal output works well for one developer going through a handful of mutants. It is harder to use when you need to:

- see a project with hundreds of mutants across dozens of files,
- share the results with a reviewer who doesn't have the `mutants/` directory,
- tell whether **this PR** made things better or worse,
- fail CI when the tests get weaker.

[**mutmut-dashboard**](https://github.com/AleTornesello/mutmut-dashboard) solves these problems. It reads what `mutmut run` leaves behind and produces an interactive HTML report similar to the one from [Stryker](https://stryker-mutator.io/), a well-known mutation testing tool for JavaScript and other languages, along with a JSON report, a Markdown summary and CI gates.

![File view with a surviving mutant opened](https://raw.githubusercontent.com/AleTornesello/mutmut-dashboard/main/docs/file-view.png)

Features:

- **A single self-contained `index.html`.** It needs no server and no CDN, works offline and opens straight from a CI artifact.
- **Overview:** a mutation score ring, a status breakdown and a file tree with a score for each file.
- **Source view:** syntax-highlighted code with a badge on every mutant. Click a badge to see the diff, the covering tests, the duration and copy buttons for `mutmut show / apply / run`.
- **Mutants view:** every mutant in one table, filterable by status, mutator and free text.
- **Comparison with a baseline:** the score change, *new* surviving mutants and *fixed* ones.
- **Quality gates:** `--break-under` and `--fail-on-new-survivors`.
- **No runtime dependencies:** standard library only, Python ≥ 3.10.

![Mutants view](https://raw.githubusercontent.com/AleTornesello/mutmut-dashboard/main/docs/mutants-view.png)

### Installing it

The source code, documentation and issue tracker are on GitHub: **[github.com/AleTornesello/mutmut-dashboard](https://github.com/AleTornesello/mutmut-dashboard)**.

```bash
pip install git+https://github.com/AleTornesello/mutmut-dashboard
```

### Generating your first report

Run mutmut as usual, then build the report from the same directory:

```bash
mutmut run
mutmut-dashboard --open
```

```
Mutation score: 25.00% (20 mutants: 9 survived, 6 no tests, 5 killed)
Wrote mutation-report/index.html
```

The dashboard reads `./mutants` and your original source files, writes `mutation-report/index.html` and opens it in the browser. In the report, `j`/`k` jump to the next or previous undetected mutant, `/` searches, and every mutant has a deep link you can paste into a review comment.

You can produce other formats at the same time:

```bash
mutmut-dashboard \
  --json report.json \
  --stryker-json mutation-testing-report.json \
  --markdown summary.md
```

The `--stryker-json` file follows the [mutation-testing-report-schema](https://github.com/stryker-mutator/mutation-testing-elements/tree/master/packages/report-schema), so it also works with Stryker's tools and dashboard.

### Comparing against main

This is where the tool helps most with AI-generated pull requests. Save the JSON report from your main branch and use it as a **baseline** on a branch:

```bash
# on main
mutmut-dashboard --json main-report.json

# on your branch
mutmut-dashboard --baseline main-report.json --baseline-label main \
                 --markdown summary.md --fail-on-new-survivors
```

In the example project I added two tests aimed at the surviving mutants of `clamp` and `deposit`. The summary shows the effect:

```
Mutation score: 45.00% (20 mutants: 9 killed, 6 no tests, 5 survived)
Compared to main: score +20.00 points, 0 new undetected, 4 fixed
```

The Markdown summary lists the fixed mutants:

| Mutant | Before | Now |
| --- | --- | --- |
| `src/calc/ops.py:5` `clamp` `10` → `11` | survived | killed |
| `src/calc/ops.py:22` `Account.deposit` `<= 0` → `< 0` | survived | killed |
| `src/calc/ops.py:22` `Account.deposit` `0` → `1` | survived | killed |
| `src/calc/ops.py:24` `Account.deposit` `self.balance += amount` → `self.balance = amount` | survived | killed |

Mutant ids such as `x_clamp__mutmut_3` change whenever a function is edited. mutmut-dashboard therefore matches mutants on **what they change** (file, function, original code and replacement), so the comparison stays correct when line numbers move.

### Quality gates

Two flags turn the report into a CI check. The command exits with code `1` when a gate fails:

- `--break-under 70` fails when the mutation score is below 70%.
- `--fail-on-new-survivors` fails when the change adds surviving mutants compared with the baseline.

My recommendation, especially for codebases with a lot of AI-written code: **start with `--fail-on-new-survivors`**. A global score threshold penalises a team for old code. The "no new survivors" rule only asks every change to come with tests that actually check it, whoever or whatever wrote it.

### GitHub Actions: report, comparison and PR comment

[mutmut-dashboard](https://github.com/AleTornesello/mutmut-dashboard) is also a GitHub Action. It builds the report, uploads it as an artifact, writes a job summary, compares with your default branch and posts the summary as a PR comment, which it updates on every push:

```yaml
name: Mutation testing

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
      - run: mutmut run --max-children 4

      - uses: AleTornesello/mutmut-dashboard@main
        id: mutation
        with:
          title: My project mutation report
          fail-on-new-survivors: "true"   # the gate that matters for PRs
          # break-under: "70"             # optional global threshold

      - run: echo "Score ${{ steps.mutation.outputs.score }}% (${{ steps.mutation.outputs.score-delta }})"
```

How it works:

- Every run uploads `report.json` in its artifact.
- On a pull request, the action finds the latest artifact from the baseline branch, downloads it and compares with it. No extra storage or service is needed.
- The PR comment has a hidden marker, so each push **updates the same comment** instead of adding a new one.
- Every mutant in the comment links to its line on GitHub.
- The report is uploaded **before** the gates run, so a failed job still has its report available.

The action also provides outputs (`score`, `score-delta`, `new-undetected`, `fixed`, `artifact-url`…) that you can use in later steps, such as a badge, a Slack message or a dashboard.

---

## Practical tips

- **Start small.** Point `source_paths` at the module you care about most (your domain logic, not your web glue code), then widen it.
- **Speed up your test suite first.** mutmut runs your tests many times, so slow tests make mutation testing slow.
- **Treat "no tests" 🫥 separately from "survived" 🙁.** The first is missing coverage, the second is missing assertions. The dashboard also shows a *covered code* score, which leaves out "no tests" mutants.
- **Accept equivalent mutants on purpose** with `# pragma: no mutate`, and say why in the comment.
- **Give surviving mutants to your assistant.** "Here is the diff of a surviving mutant; write a test that kills it" is one of the most effective prompts for improving a test suite.
- **Gate on change, not on the absolute score.** `--fail-on-new-survivors` is easier to adopt and harder to game than a threshold.

---

## Conclusion

AI has made writing code and tests cheap. Knowing whether those tests protect you is still hard. Coverage can't answer that question, because it only shows that code was run, not that it was checked.

Mutation testing answers the question directly: *if this line were wrong, would anything fail?* **mutmut** brings it to Python with almost no setup, and **mutmut-dashboard** turns the results into something you can review, share and enforce in CI: an interactive report, a PR comment that shows exactly which mutants a change adds or fixes, and a gate that stops a PR from making your tests weaker.

Try it on one module this week:

```bash
pip install mutmut pytest git+https://github.com/AleTornesello/mutmut-dashboard
mutmut run
mutmut-dashboard --open
```

The first report usually finds a few gaps you didn't know about.

🔗 **Links**

- mutmut-dashboard: [github.com/AleTornesello/mutmut-dashboard](https://github.com/AleTornesello/mutmut-dashboard)
- mutmut: [github.com/boxed/mutmut](https://github.com/boxed/mutmut)
- Complete example workflow: [mutation-report.yml](https://github.com/AleTornesello/mutmut-dashboard/blob/main/.github/workflows/mutation-report.yml)

---

*mutmut-dashboard is open source: [github.com/AleTornesello/mutmut-dashboard](https://github.com/AleTornesello/mutmut-dashboard). Issues, ideas and stars are welcome.*
