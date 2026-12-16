import json
import sys
import textwrap
from pathlib import Path

import pytest

from mutmut_batch import batch

FAKE_MUTMUT = textwrap.dedent(
    '''
    import json, sys
    from pathlib import Path

    args = sys.argv[2:]  # after "run"
    pattern = args[0]                                  # e.g. pkg.mod.x_*
    module = pattern[: -len(".x_*")]
    if module.endswith("empty"):
        raise AssertionError("Filtered for specific mutants, but nothing matches")
    if module.endswith("broken"):
        sys.exit(3)
    rel = "src/" + module.replace(".", "/") + ".py"
    if not Path(rel).exists():
        rel = "src/" + module.replace(".", "/") + "/__init__.py"
    out = Path("mutants") / rel
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(Path(rel).read_text())
    Path(str(out) + ".meta").write_text(json.dumps({"exit_code_by_key": {
        module + ".x_f__mutmut_1": 1, module + ".x_f__mutmut_2": 0}}))
    # like mutmut: stats accumulate over runs
    stats_file = Path("mutants/mutmut-stats.json")
    stats = json.loads(stats_file.read_text()) if stats_file.exists() else {
        "tests_by_mangled_function_name": {}, "duration_by_test": {}, "function_hashes": {}}
    stats["tests_by_mangled_function_name"][module + ".x_f"] = ["tests/t.py::t_" + module]
    stats["duration_by_test"]["tests/t.py::t_" + module] = 0.5
    stats["function_hashes"][module + ".x_f"] = "abc"
    stats_file.write_text(json.dumps(stats))
    '''
)


@pytest.fixture
def project(tmp_path):
    for name in ("a", "b", "empty", "broken"):
        (tmp_path / "src" / "pkg").mkdir(parents=True, exist_ok=True)
        (tmp_path / "src" / "pkg" / f"{name}.py").write_text(f"def f(): return '{name}'\n")
    (tmp_path / "src" / "pkg" / "__init__.py").write_text("")
    (tmp_path / "fake_mutmut.py").write_text(FAKE_MUTMUT)
    return tmp_path


def run(project, *extra, command="run"):
    return batch.main(
        [command, "--project-root", str(project), "--mutmut-cmd", f"{sys.executable} {project / 'fake_mutmut.py'}", *extra]
        if command == "run"
        else [command, "--project-root", str(project), *extra]
    )


def state_of(project):
    return json.loads((project / ".mutmut-batch" / "state.json").read_text())["files"]


def test_module_names_and_patterns():
    assert batch.module_name("src/calc/ops.py") == "calc.ops"
    assert batch.module_name("calc/ops.py") == "calc.ops"
    assert batch.module_name("src/calc/__init__.py") == "calc"
    assert batch.mutant_patterns("src/calc/ops.py") == ["calc.ops.x_*", "calc.ops.xǁ*"]


def test_discover_honours_mutmut_config(project):
    (project / "pyproject.toml").write_text(
        '[tool.mutmut]\nsource_paths = ["src/"]\ndo_not_mutate = ["src/pkg/b.py"]\n'
    )
    files = batch.discover_files(project)
    assert "src/pkg/b.py" not in files and "src/pkg/a.py" in files
    only_pkg = batch.discover_files(project, exclude=["*/a.py"], include=["src/pkg/*"])
    assert "src/pkg/a.py" not in only_pkg and "src/pkg/__init__.py" in only_pkg


def test_run_in_batches_skips_done_files(project, capsys):
    assert run(project, "--limit", "2") == 0
    first = state_of(project)
    assert sorted(first) == ["src/pkg/__init__.py", "src/pkg/a.py"]

    # the second batch only runs what is left; the broken file is reported
    assert run(project) == 1
    assert "2 already done, 3 to run" in capsys.readouterr().out
    files = state_of(project)
    assert files["src/pkg/a.py"] == first["src/pkg/a.py"]  # untouched, not rerun
    assert files["src/pkg/b.py"]["status"] == "done"
    assert files["src/pkg/empty.py"]["status"] == "empty"
    assert files["src/pkg/broken.py"]["status"] == "failed"

    # third run: only the failed file is retried
    run(project, "--dry-run")
    assert capsys.readouterr().out.count("would run") == 1


def test_changed_source_is_rerun(project, capsys):
    run(project, "--include", "src/pkg/a.py")
    capsys.readouterr()
    (project / "src/pkg/a.py").write_text("def f(): return 2\n")
    run(project, "--include", "src/pkg/a.py")
    assert state_of(project)["src/pkg/a.py"]["source_sha"] == batch.sha256_file(project / "src/pkg/a.py")
    # unchanged now, so nothing left to run
    run(project, "--include", "src/pkg/a.py", "--dry-run")
    assert "0 to run" in capsys.readouterr().out


def test_merge_combines_every_file(project):
    run(project)
    merged = project / ".mutmut-batch" / "merged" / "mutants"
    metas = sorted(p.relative_to(merged).as_posix() for p in merged.rglob("*.meta"))
    assert metas == ["src/pkg/__init__.py.meta", "src/pkg/a.py.meta", "src/pkg/b.py.meta"]
    stats = json.loads((merged / "mutmut-stats.json").read_text())
    assert sorted(stats["tests_by_mangled_function_name"]) == ["pkg.a.x_f", "pkg.b.x_f", "pkg.x_f"]
    assert len(stats["duration_by_test"]) == 3


def test_merge_from_several_state_dirs(project, tmp_path_factory):
    other = tmp_path_factory.mktemp("machine2")
    for rel in ("src/pkg/a.py", "src/pkg/b.py"):
        (other / rel).parent.mkdir(parents=True, exist_ok=True)
        (other / rel).write_text((project / rel).read_text())
    (other / "fake_mutmut.py").write_text(FAKE_MUTMUT)
    run(project, "--include", "src/pkg/a.py")
    run(other, "--include", "src/pkg/b.py")
    out = project / "merged"
    code = batch.main(
        ["merge", "--project-root", str(project), "-o", str(out), "--also-state", str(other / ".mutmut-batch")]
    )
    assert code == 0
    assert sorted(p.name for p in out.rglob("*.meta")) == ["a.py.meta", "b.py.meta"]


def test_shards_partition_the_files(project):
    files = batch.discover_files(project)
    taken = [[f for f in files if batch.in_shard(f, (i, 3))] for i in (1, 2, 3)]
    assert sorted(sum(taken, [])) == files


def test_merged_dir_feeds_the_dashboard(project):
    # a real mutants dir produced by mutmut 3 can be merged and rendered
    fixture = Path(__file__).parent / "fixtures" / "mutmut3" / "project"
    state = project / "st"
    snap = state / "files" / "ops"
    snap.mkdir(parents=True)
    src = fixture / "mutants" / "src" / "calc" / "ops.py"
    (snap / "meta").write_text(Path(str(src) + ".meta").read_text())
    (snap / "mutated").write_text(src.read_text())
    (state / "state.json").write_text(
        json.dumps({"version": 1, "files": {"src/calc/ops.py": {"status": "done", "snapshot": "files/ops", "finished_at": "2026-01-01"}}})
    )
    out = project / "merged"
    assert batch.merge([state], out, fixture) == 1
    from mutmut_dashboard.cli import main

    assert main(["--mutants-dir", str(out), "--project-root", str(fixture), "-o", str(project / "r" / "index.html")]) == 0


def test_merge_refuses_paths_leaving_the_output_dir(project, tmp_path):
    run(project, "--include", "src/pkg/a.py")
    state = json.loads((project / ".mutmut-batch" / "state.json").read_text())
    state["files"]["../../evil.py"] = dict(state["files"]["src/pkg/a.py"])
    (project / ".mutmut-batch" / "state.json").write_text(json.dumps(state))
    with pytest.raises(ValueError, match="unsafe path"):
        batch.merge([project / ".mutmut-batch"], project / "out", project)
    assert not (project.parent / "evil.py").exists()


def test_merge_does_not_delete_arbitrary_directories(project):
    run(project, "--include", "src/pkg/a.py")
    keep = project / "precious"
    keep.mkdir()
    (keep / "data.txt").write_text("x")
    assert batch.main(["merge", "--project-root", str(project), "-o", str(keep)]) == 2
    assert (keep / "data.txt").exists()
    assert batch.main(["merge", "--project-root", str(project), "-o", str(project)]) == 2
    assert (project / "src").exists()
