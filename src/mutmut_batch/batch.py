"""Run mutmut one source file at a time, keep the results and merge them.

``mutmut run`` on a big project can take hours and every run overwrites the
results of the previous one. ``mutmut-batch`` runs mutmut once per source file,
snapshots what mutmut produced for that file and remembers it in a state
directory. A later invocation skips the files that are already done (and whose
source did not change), so the work can be spread over many batches, resumed
after a crash and even split over several machines.

``mutmut-batch merge`` rebuilds a regular ``mutants/`` directory out of the
snapshots, which ``mutmut-dashboard`` (or ``mutmut results``) can read.

State directory layout (default ``.mutmut-batch``)::

    state.json                      per-file status, source hash, counts
    files/<slug>/{meta,mutated,spans,stats.json}   snapshot of one file
    logs/<slug>.log                 mutmut output of the last run
    merged/mutants/                 output of ``merge``
"""

from __future__ import annotations

import argparse
import fnmatch
import hashlib
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

from mutmut_dashboard.model import Counts, status_for_exit_code

STATE_VERSION = 1
CLASS_SEP = "ǁ"  # mutmut's separator between class and method names

DONE, EMPTY, FAILED, TIMEOUT = "done", "empty", "failed", "timeout"
FINISHED = (DONE, EMPTY)  # statuses that are not run again

EXIT_OK = 0
EXIT_FAILURES = 1
EXIT_INPUT_ERROR = 2
EXIT_INTERRUPTED = 130


# --------------------------------------------------------------------------- #
# Discovering the files mutmut would mutate
# --------------------------------------------------------------------------- #


def _read_mutmut_config(project: Path) -> dict:
    """The ``[tool.mutmut]`` table of pyproject.toml, or ``[mutmut]`` of setup.cfg."""
    pyproject = project / "pyproject.toml"
    if pyproject.is_file():
        try:
            import tomllib  # Python >= 3.11
        except ModuleNotFoundError:  # pragma: no cover - Python 3.10
            try:
                import tomli as tomllib  # type: ignore[no-redef]
            except ModuleNotFoundError:
                tomllib = None  # type: ignore[assignment]
        if tomllib is not None:
            try:
                data = tomllib.loads(pyproject.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                data = {}
            table = data.get("tool", {}).get("mutmut")
            if table is not None:
                return table
    setup_cfg = project / "setup.cfg"
    if setup_cfg.is_file():
        import configparser

        cp = configparser.ConfigParser()
        try:
            cp.read(setup_cfg, encoding="utf-8")
        except (OSError, configparser.Error):
            return {}
        if cp.has_section("mutmut"):
            out: dict = {}
            for key, raw in cp.items("mutmut"):
                items = [x.strip() for x in re.split(r"[\n,]", raw) if x.strip()]
                out[key] = items if key in _LIST_KEYS else raw.strip()
            return out
    return {}


_LIST_KEYS = {"source_paths", "paths_to_mutate", "only_mutate", "do_not_mutate"}


def _listify(value: object) -> list[str]:
    if value is None:
        return []
    if isinstance(value, str):
        return [value]
    return [str(v) for v in value]  # type: ignore[union-attr]


def _guess_source_paths(project: Path) -> list[str]:
    """Same fallbacks as mutmut itself."""
    this_dir = project.resolve().name
    for cand in ("lib", "src", this_dir, this_dir.replace("-", "_"), this_dir.replace(" ", "_")):
        if (project / cand).is_dir():
            return [cand]
    return []


def discover_files(
    project: Path,
    source_paths: list[str] | None = None,
    include: list[str] | None = None,
    exclude: list[str] | None = None,
) -> list[str]:
    """Project-relative POSIX paths of the Python files to mutate, sorted.

    Honours ``source_paths``, ``only_mutate`` and ``do_not_mutate`` of the mutmut
    configuration, like mutmut does. ``include``/``exclude`` are extra fnmatch globs.
    """
    cfg = _read_mutmut_config(project)
    roots = source_paths or _listify(cfg.get("source_paths")) or _listify(cfg.get("paths_to_mutate"))
    roots = roots or _guess_source_paths(project)
    only = _listify(cfg.get("only_mutate"))
    skip = _listify(cfg.get("do_not_mutate"))

    found: set[str] = set()
    for root in roots:
        base = (project / root)
        if base.is_file():
            candidates = [base]
        elif base.is_dir():
            candidates = []
            for dirpath, dirnames, names in os.walk(base):
                dirnames[:] = sorted(d for d in dirnames if d not in _SKIP_DIRS)
                candidates += [Path(dirpath, n) for n in names if n.endswith(".py")]
        else:
            continue
        for path in candidates:
            found.add(path.resolve().relative_to(project.resolve()).as_posix())

    def keep(rel: str) -> bool:
        if only and not any(fnmatch.fnmatch(rel, p) for p in only):
            return False
        if any(fnmatch.fnmatch(rel, p) for p in skip):
            return False
        if include and not any(fnmatch.fnmatch(rel, p) for p in include):
            return False
        return not (exclude and any(fnmatch.fnmatch(rel, p) for p in exclude))

    return sorted(rel for rel in found if keep(rel))


_SKIP_DIRS = {"__pycache__", ".git", ".venv", "venv", "node_modules", ".tox", "mutants"}


def module_name(rel_path: str) -> str:
    """The module part of mutmut's mutant names, e.g. ``src/calc/ops.py`` -> ``calc.ops``."""
    name = rel_path[: -len(".py")].replace("/", ".")
    if name.startswith("src."):
        name = name[len("src.") :]
    if name.endswith(".__init__"):
        name = name[: -len(".__init__")]
    return name


def mutant_patterns(rel_path: str) -> list[str]:
    """Globs for ``mutmut run`` selecting only the mutants of one file.

    ``<module>.*`` would also match the submodules of a package's ``__init__``,
    so the function part (``x_name`` / ``xǁClassǁname``) is part of the pattern.
    """
    module = module_name(rel_path)
    return [f"{module}.x_*", f"{module}.x{CLASS_SEP}*"]


def _module_of_key(key: str) -> str:
    """Module of a stats key such as ``calc.ops.x_add`` (mirrors mutmut)."""
    parts = key.split(".")
    for i in range(len(parts) - 1, -1, -1):
        if parts[i].startswith("x_") or parts[i].startswith("x" + CLASS_SEP):
            return ".".join(parts[:i])
    return key.rsplit(".", 1)[0] if "." in key else key


# --------------------------------------------------------------------------- #
# State
# --------------------------------------------------------------------------- #


def slug(rel_path: str) -> str:
    return re.sub(r"[^A-Za-z0-9_.-]+", "_", rel_path) + "-" + hashlib.sha256(rel_path.encode()).hexdigest()[:8]


def safe_join(base: Path, rel: str) -> Path:
    """``base / rel``, refusing absolute paths and anything that escapes ``base`` (``..``, symlinks)."""
    if not rel or Path(rel).is_absolute():
        raise ValueError(f"unsafe path in the state: {rel!r}")
    target = (base / rel).resolve()
    if not target.is_relative_to(base.resolve()):
        raise ValueError(f"unsafe path in the state: {rel!r}")
    return target


def sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def load_state(state_dir: Path) -> dict:
    path = state_dir / "state.json"
    if not path.exists():
        return {"version": STATE_VERSION, "files": {}}
    try:
        state = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise ValueError(f"cannot read {path}: {exc}") from exc
    if state.get("version") != STATE_VERSION:
        raise ValueError(f"{path}: unsupported state version {state.get('version')!r}")
    return state


def save_state(state_dir: Path, state: dict) -> None:
    state_dir.mkdir(parents=True, exist_ok=True)
    tmp = state_dir / "state.json.tmp"
    tmp.write_text(json.dumps(state, indent=2, sort_keys=True), encoding="utf-8")
    tmp.replace(state_dir / "state.json")  # atomic: a crash never leaves a half-written state


def is_finished(entry: dict | None, source_sha: str) -> bool:
    return bool(entry) and entry["status"] in FINISHED and entry.get("source_sha") == source_sha


def count_meta(meta_path: Path) -> Counts:
    counts = Counts()
    meta = json.loads(meta_path.read_text(encoding="utf-8"))
    for exit_code in meta.get("exit_code_by_key", {}).values():
        counts.add(status_for_exit_code(exit_code))
    return counts


# --------------------------------------------------------------------------- #
# Snapshots
# --------------------------------------------------------------------------- #


def snapshot_file(mutants_dir: Path, rel_path: str, snap_dir: Path) -> bool:
    """Copy what mutmut produced for ``rel_path`` into ``snap_dir``. False if there is no result."""
    meta = mutants_dir / (rel_path + ".meta")
    if not meta.is_file():
        return False
    if snap_dir.exists():
        shutil.rmtree(snap_dir)
    snap_dir.mkdir(parents=True)
    shutil.copy2(meta, snap_dir / "meta")
    for src, dst in ((mutants_dir / rel_path, "mutated"), (mutants_dir / (rel_path + ".spans"), "spans")):
        if src.is_file():
            shutil.copy2(src, snap_dir / dst)

    # the slice of mutmut-stats.json that belongs to this file
    stats_path = mutants_dir / "mutmut-stats.json"
    if stats_path.is_file():
        stats = json.loads(stats_path.read_text(encoding="utf-8"))
        module = module_name(rel_path)
        mine = {k for k in stats.get("function_hashes", {}) if _module_of_key(k) == module}
        tests_by_fn = {
            k: v for k, v in stats.get("tests_by_mangled_function_name", {}).items() if _module_of_key(k) == module
        }
        tests = {t for ts in tests_by_fn.values() for t in ts}
        piece = {
            "tests_by_mangled_function_name": tests_by_fn,
            "function_hashes": {k: v for k, v in stats.get("function_hashes", {}).items() if k in mine},
            "function_dependencies": {
                k: v for k, v in stats.get("function_dependencies", {}).items() if _module_of_key(k) == module
            },
            "duration_by_test": {k: v for k, v in stats.get("duration_by_test", {}).items() if k in tests},
            # run wide values: the merge keeps the most recent ones
            "globals": {
                k: stats[k]
                for k in ("config_fingerprint", "watched_file_hashes", "test_file_hashes", "git_commit")
                if k in stats
            },
        }
        (snap_dir / "stats.json").write_text(json.dumps(piece, ensure_ascii=False), encoding="utf-8")
    return True


# --------------------------------------------------------------------------- #
# Running mutmut
# --------------------------------------------------------------------------- #


class Interrupted(Exception):
    pass


def run_mutmut(cmd: list[str], cwd: Path, log_path: Path, timeout: float | None) -> tuple[int | None, str]:
    """Run ``cmd`` writing its output to ``log_path``. Returns (returncode or None on timeout, tail of output)."""
    log_path.parent.mkdir(parents=True, exist_ok=True)
    with log_path.open("wb") as log:
        proc = subprocess.Popen(cmd, cwd=cwd, stdout=log, stderr=subprocess.STDOUT, start_new_session=True)
        try:
            rc: int | None = proc.wait(timeout=timeout)
        except subprocess.TimeoutExpired:
            _kill_group(proc)
            rc = None
        except KeyboardInterrupt:
            _kill_group(proc)
            raise Interrupted from None
    return rc, log_path.read_text(encoding="utf-8", errors="replace")[-4000:]


def _kill_group(proc: subprocess.Popen) -> None:
    try:
        os.killpg(proc.pid, signal.SIGTERM)
        proc.wait(timeout=20)
    except (ProcessLookupError, subprocess.TimeoutExpired):
        try:
            os.killpg(proc.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
        proc.wait()


def fmt_duration(seconds: float) -> str:
    seconds = int(seconds)
    h, rem = divmod(seconds, 3600)
    m, s = divmod(rem, 60)
    return f"{h}h{m:02d}m{s:02d}s" if h else f"{m}m{s:02d}s" if m else f"{s}s"


def _score_text(counts: dict) -> str:
    c = Counts(total=sum(counts.values()), by_status=dict(counts))
    return "n/a" if c.score is None else f"{c.score:.1f}%"


def parse_shard(text: str) -> tuple[int, int]:
    m = re.fullmatch(r"(\d+)/(\d+)", text)
    if not m or not 1 <= int(m[1]) <= int(m[2]):
        raise argparse.ArgumentTypeError("expected INDEX/TOTAL with 1 <= INDEX <= TOTAL, e.g. 2/4")
    return int(m[1]), int(m[2])


def in_shard(rel_path: str, shard: tuple[int, int] | None) -> bool:
    if shard is None:
        return True
    index, total = shard
    return int(hashlib.sha256(rel_path.encode()).hexdigest(), 16) % total == index - 1


def cmd_run(args: argparse.Namespace) -> int:
    project: Path = args.project_root.resolve()
    state_dir: Path = args.state_dir if args.state_dir.is_absolute() else project / args.state_dir
    mutants_dir = project / args.mutants_dir

    files = discover_files(project, args.source_path, args.include, args.exclude)
    if not files:
        print("error: no Python files to mutate found (use --source-path or [tool.mutmut] source_paths)", file=sys.stderr)
        return EXIT_INPUT_ERROR
    files = [f for f in files if in_shard(f, args.shard)]
    try:
        state = load_state(state_dir)
    except ValueError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return EXIT_INPUT_ERROR

    todo: list[tuple[str, str]] = []
    skipped = 0
    for rel in files:
        sha = sha256_file(project / rel)
        if not args.force and is_finished(state["files"].get(rel), sha):
            skipped += 1
        else:
            todo.append((rel, sha))
    if args.only_failed:
        todo = [(r, s) for r, s in todo if state["files"].get(r, {}).get("status") in (FAILED, TIMEOUT)]
    if args.limit is not None:
        todo = todo[: args.limit]

    print(f"{len(files)} files, {skipped} already done, {len(todo)} to run" + (f" (shard {args.shard[0]}/{args.shard[1]})" if args.shard else ""))
    if args.dry_run:
        for rel, _ in todo:
            print(f"  would run {rel}")
        return EXIT_OK

    started = time.monotonic()
    failures = 0
    for i, (rel, sha) in enumerate(todo, 1):
        if args.max_time is not None and time.monotonic() - started >= args.max_time:
            print(f"time budget of {fmt_duration(args.max_time)} used, stopping ({len(todo) - i + 1} files left)")
            break
        log_path = state_dir / "logs" / (slug(rel) + ".log")
        cmd = [*args.mutmut_cmd, "run", *mutant_patterns(rel), *args.mutmut_arg]
        print(f"[{i}/{len(todo)}] {rel} ...", end=" ", flush=True)
        t0 = time.monotonic()
        try:
            rc, tail = run_mutmut(cmd, project, log_path, args.file_timeout)
        except Interrupted:
            print("interrupted")
            print(f"progress is saved in {state_dir}; run the same command again to continue")
            return EXIT_INTERRUPTED
        elapsed = time.monotonic() - t0

        entry: dict = {"source_sha": sha, "finished_at": now_iso(), "duration": round(elapsed, 1), "log": str(log_path.relative_to(state_dir))}
        if rc is None:
            entry["status"] = TIMEOUT
            print(f"timeout after {fmt_duration(elapsed)}")
        elif rc != 0 and "nothing matches" in tail:
            entry["status"] = EMPTY
            entry["counts"] = {}
            print(f"no mutants ({fmt_duration(elapsed)})")
        elif rc != 0:
            entry["status"] = FAILED
            entry["returncode"] = rc
            print(f"mutmut failed with exit code {rc}, see {log_path}")
        else:
            snap = state_dir / "files" / slug(rel)
            if not snapshot_file(mutants_dir, rel, snap):
                entry["status"] = FAILED
                print(f"mutmut produced no results for it, see {log_path}")
            else:
                counts = count_meta(snap / "meta")
                entry.update(status=DONE, counts=counts.by_status, total=counts.total)
                print(f"{counts.total} mutants, score {_score_text(counts.by_status)} ({fmt_duration(elapsed)})")
        if entry["status"] in (FAILED, TIMEOUT):
            failures += 1
        entry["snapshot"] = f"files/{slug(rel)}" if entry["status"] == DONE else None
        state["files"][rel] = entry
        save_state(state_dir, state)

    print_summary(state, [f for f in discover_files(project, args.source_path, args.include, args.exclude)])
    if args.merge:
        try:
            merge([state_dir], state_dir / "merged" / "mutants", project)
        except ValueError as exc:
            print(f"error: {exc}", file=sys.stderr)
            return EXIT_INPUT_ERROR
        print(f"merged results: {state_dir / 'merged' / 'mutants'}")
    return EXIT_FAILURES if failures else EXIT_OK


# --------------------------------------------------------------------------- #
# status / merge
# --------------------------------------------------------------------------- #


def print_summary(state: dict, files: list[str]) -> None:
    by_state: dict[str, int] = {}
    total = Counts()
    for rel in files:
        entry = state["files"].get(rel)
        key = entry["status"] if entry else "pending"
        by_state[key] = by_state.get(key, 0) + 1
        if entry and entry["status"] == DONE:
            total.merge(Counts(total=entry["total"], by_status=entry["counts"]))
    parts = ", ".join(f"{n} {k}" for k, n in sorted(by_state.items()))
    score = "n/a" if total.score is None else f"{total.score:.2f}%"
    print(f"\nfiles: {parts}\nmutants so far: {total.total}, mutation score {score}")


def cmd_status(args: argparse.Namespace) -> int:
    project = args.project_root.resolve()
    state_dir = args.state_dir if args.state_dir.is_absolute() else project / args.state_dir
    try:
        state = load_state(state_dir)
    except ValueError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return EXIT_INPUT_ERROR
    files = discover_files(project, args.source_path, args.include, args.exclude)
    for rel in files:
        entry = state["files"].get(rel)
        if entry is None:
            status = "pending"
        elif entry["status"] in FINISHED and entry.get("source_sha") != sha256_file(project / rel):
            status = "changed"
        else:
            status = entry["status"]
        if args.verbose or status != DONE:
            extra = ""
            if entry and entry["status"] == DONE:
                extra = f"  {entry['total']} mutants, {_score_text(entry['counts'])}"
            print(f"{status:8} {rel}{extra}")
    print_summary(state, files)
    stale = sorted(set(state["files"]) - set(files))
    if stale:
        print(f"{len(stale)} files in the state are no longer in the source tree (kept, but merged anyway)")
    return EXIT_OK


def merge(state_dirs: list[Path], out_dir: Path, project: Path) -> int:
    """Build a ``mutants`` directory from the snapshots of one or more state dirs.

    When a file is in several state dirs the most recently finished one wins.
    Returns the number of merged files.
    """
    best: dict[str, tuple[str, Path]] = {}
    for sd in state_dirs:
        state = load_state(sd)
        for rel, entry in state["files"].items():
            if entry["status"] != DONE or not entry.get("snapshot"):
                continue
            safe_join(project, rel)  # the file name becomes a path below out_dir
            snap = safe_join(sd, entry["snapshot"])
            if not (snap / "meta").is_file():
                continue
            if rel not in best or entry["finished_at"] > best[rel][0]:
                best[rel] = (entry["finished_at"], snap)

    out_dir = out_dir.resolve()
    if out_dir.exists():
        # only ever replace a previous merge result, never an arbitrary directory (e.g. -o .)
        if any(out_dir.iterdir()) and not (out_dir / "mutmut-stats.json").is_file():
            raise ValueError(f"refusing to overwrite {out_dir}: it is not a merged mutants directory")
        if out_dir == project.resolve() or out_dir in project.resolve().parents:
            raise ValueError(f"refusing to overwrite {out_dir}: it contains the project")
        shutil.rmtree(out_dir)
    out_dir.mkdir(parents=True)

    merged: dict = {
        "tests_by_mangled_function_name": {},
        "duration_by_test": {},
        "stats_time": 0.0,
        "function_hashes": {},
        "function_dependencies": {},
    }
    latest_globals: tuple[str, dict] = ("", {})
    for rel, (finished_at, snap) in sorted(best.items()):
        target = safe_join(out_dir, rel)
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(snap / "meta", out_dir / (rel + ".meta"))
        if (snap / "mutated").is_file():
            shutil.copy2(snap / "mutated", target)
        if (snap / "spans").is_file():
            shutil.copy2(snap / "spans", out_dir / (rel + ".spans"))
        if (snap / "stats.json").is_file():
            piece = json.loads((snap / "stats.json").read_text(encoding="utf-8"))
            for key in ("tests_by_mangled_function_name", "duration_by_test", "function_hashes", "function_dependencies"):
                merged[key].update(piece.get(key, {}))
            if finished_at >= latest_globals[0]:
                latest_globals = (finished_at, piece.get("globals", {}))
    merged.update(latest_globals[1])
    (out_dir / "mutmut-stats.json").write_text(json.dumps(merged, indent=4, ensure_ascii=False), encoding="utf-8")
    return len(best)


def cmd_merge(args: argparse.Namespace) -> int:
    project = args.project_root.resolve()
    state_dirs = [d if d.is_absolute() else project / d for d in [args.state_dir, *args.also_state]]
    out_dir = args.output if args.output.is_absolute() else project / args.output
    try:
        n = merge(state_dirs, out_dir, project)
    except ValueError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return EXIT_INPUT_ERROR
    if n == 0:
        print("error: no finished files to merge", file=sys.stderr)
        return EXIT_INPUT_ERROR
    print(f"merged {n} files into {out_dir}")
    if args.report is not None:
        from mutmut_dashboard.cli import main as dashboard_main

        return dashboard_main(
            ["--mutants-dir", str(out_dir), "--project-root", str(project), "-o", str(args.report / "index.html"), *args.dashboard_args]
        )
    print(f"build the report with: mutmut-dashboard --mutants-dir {out_dir} --project-root {project}")
    return EXIT_OK


# --------------------------------------------------------------------------- #
# Command line
# --------------------------------------------------------------------------- #


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="mutmut-batch",
        description="Run mutmut one file at a time, resume where you left off and merge the results.",
        epilog=(
            "Examples:\n"
            "  mutmut-batch run --limit 20            # a batch of 20 files, then stop\n"
            "  mutmut-batch run --max-time 2h         # run for at most two hours\n"
            "  mutmut-batch run                       # continue: finished files are skipped\n"
            "  mutmut-batch status\n"
            "  mutmut-batch merge --report mutation-report -- --break-under 70\n"
            "  mutmut-batch run --shard 1/3           # on machine 1 of 3"
        ),
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--project-root", type=Path, default=Path("."), help="where mutmut runs (default: .)")
    common.add_argument("--state-dir", type=Path, default=Path(".mutmut-batch"), help="where results are kept (default: .mutmut-batch)")

    files = argparse.ArgumentParser(add_help=False)
    files.add_argument("--source-path", action="append", metavar="PATH", help="directory or file to mutate; default: mutmut's source_paths")
    files.add_argument("--include", action="append", metavar="GLOB", help="only files matching this glob, e.g. 'src/billing/*'")
    files.add_argument("--exclude", action="append", metavar="GLOB", help="skip files matching this glob")

    sub = p.add_subparsers(dest="command", required=True)

    r = sub.add_parser("run", parents=[common, files], help="mutate the files that are not done yet")
    r.add_argument("--limit", type=int, metavar="N", help="run at most N files in this invocation")
    r.add_argument("--max-time", type=parse_duration, metavar="DURATION", help="do not start new files after this long (e.g. 90m, 2h)")
    r.add_argument("--file-timeout", type=parse_duration, metavar="DURATION", help="kill mutmut when one file takes longer")
    r.add_argument("--force", action="store_true", help="rerun files even when they are done and unchanged")
    r.add_argument("--only-failed", action="store_true", help="only retry files that failed or timed out earlier")
    r.add_argument("--shard", type=parse_shard, metavar="I/N", help="take the I-th of N stable slices of the files (several machines)")
    r.add_argument("--dry-run", action="store_true", help="list what would run")
    r.add_argument("--mutants-dir", type=Path, default=Path("mutants"), help="mutmut's mutants dir (default: mutants)")
    r.add_argument("--mutmut-cmd", default="mutmut", help="how to start mutmut, e.g. 'python -m mutmut' (default: mutmut)")
    r.add_argument("--mutmut-arg", action="append", default=[], metavar="ARG", help="extra argument for `mutmut run`, repeatable (e.g. --mutmut-arg=--max-children=8)")
    r.add_argument("--no-merge", dest="merge", action="store_false", help="do not rebuild the merged mutants dir at the end")
    r.set_defaults(func=cmd_run)

    s = sub.add_parser("status", parents=[common, files], help="what is done, pending or failed")
    s.add_argument("-v", "--verbose", action="store_true", help="also list finished files")
    s.set_defaults(func=cmd_status)

    m = sub.add_parser("merge", parents=[common], help="rebuild a mutants dir from the finished files")
    m.add_argument("-o", "--output", type=Path, default=Path(".mutmut-batch/merged/mutants"), help="output directory")
    m.add_argument("--also-state", action="append", default=[], type=Path, metavar="DIR", help="state dir of another machine to merge in, repeatable")
    m.add_argument("--report", type=Path, metavar="DIR", help="also build the HTML report into DIR (arguments after `--` go to mutmut-dashboard)")
    m.add_argument("dashboard_args", nargs=argparse.REMAINDER, help=argparse.SUPPRESS)
    m.set_defaults(func=cmd_merge)
    return p


def parse_duration(text: str) -> float:
    m = re.fullmatch(r"(\d+(?:\.\d+)?)([smhd]?)", text.strip())
    if not m:
        raise argparse.ArgumentTypeError("expected a duration like 90, 30m, 2h")
    return float(m[1]) * {"": 1, "s": 1, "m": 60, "h": 3600, "d": 86400}[m[2]]


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    if getattr(args, "mutmut_cmd", None) is not None:
        import shlex

        args.mutmut_cmd = shlex.split(args.mutmut_cmd)
    if getattr(args, "dashboard_args", None) and args.dashboard_args[0] == "--":
        args.dashboard_args = args.dashboard_args[1:]
    return args.func(args)


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
