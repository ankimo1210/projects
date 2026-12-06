"""`coding-eval run` and `coding-eval status`: the measurement's command line.

    coding-eval [--config-dir DIR] run --condition ID [--tasks a,b] [--pilot]
    coding-eval [--config-dir DIR] status

`run` runs the (task, condition) pairs of one condition that are still to be run as one Harbor job
of `coding_eval.harbor_agent.SubscriptionMiniAgent`:

1. It reads the configuration (coding-eval/config/, or --config-dir), takes the tasks of
   tasks.toml (in its order; --tasks keeps those named), and holds a lock per condition (and one on
   the shared Codex home for a Codex condition) for as long as it runs.
2. For a Codex condition it fetches the live model catalog with the pinned binary (`codex debug
   models`, a network call that makes no model request) and writes the isolated home with it
   (`write_codex_home`), with the one spelling of the home and the interpreter the agent uses.
   Then, for every condition, it runs the checks every trial would need to pass
   (`check_configuration`: the pinned binary, the token, the Codex home, the scratch root), checks
   that the pinned TB4 copy is at the commit tasks.toml pins (R56), and asks the pre-flight hook
   (`preflight`, filled by Task 12).
3. It reconciles the earlier job outputs with the ledger (`coding_eval.outcome.reconcile`): a pair
   that passed or failed is skipped, an invalid one is run again while it has restarts left
   (`invalid_retry_limit`), and one that has used them up is excluded and listed.
4. It runs Harbor on the pairs left: the agent with `override_timeout_sec` of 30 days in a `-c`
   job file (R54: Harbor counts held time against the agent's limit and holds repeat, a nightly one
   of 16 h and a weekly one of up to 8 days, while the agent counts the 8 h of active time
   itself; Harbor's `-a` would replace the job file's agent and drop the override, so the agent is
   named in that file, with `--ak condition=<id>` as the brief has it), the pinned copy (`-p`),
   `--env docker`, `--n-concurrent <concurrency>`, one attempt each, and the job directory
   `<data_root>/jobs/<condition>-<date>` (`-2`, `-3`, ... when that name is taken: a new job, never
   a resumed one). The night window is the gate's: `run` may start at any time, and the trials
   wait in their containers until a model call may be made (spec section 12).
5. While Harbor runs, a trial that met a configuration error (`harbor_agent.STOP_FILE` in the job
   directory) stops it (SIGTERM, which Harbor turns into a clean cancellation), and `run` fails
   with that error. A SIGTERM to `run` goes on to Harbor; a Ctrl-C reaches Harbor from the
   terminal, and `run` waits for it to end. Then it reconciles again and prints where each pair
   stands. An invalid trial is retried by running `run` again.

`--pilot` is the wiring check (T14): the tasks of --tasks, or the first two of tasks.toml, one
attempt each, decided or not, in a job named `pilot-<condition>-<date>`. Pilot jobs are not part of
the measurement's reconciliation (`coding_eval.outcome`).

`status` prints, for each provider, the points of its weekly quota this measurement has used and
the cap, when the week resets, whether a trial would be admitted now (and if not, why and until
when), the last quota probe, and, for each of its conditions, the pairs decided, to run and
excluded.
"""

import argparse
import contextlib
import fcntl
import json
import os
import signal
import subprocess
import sys
from collections.abc import Iterator, Sequence
from datetime import datetime
from pathlib import Path
from typing import IO, Any
from zoneinfo import ZoneInfo

from coding_eval.cli_codex import write_codex_home
from coding_eval.cli_common import build_env, write_text_atomic
from coding_eval.config import Condition, TaskSet
from coding_eval.episode import SystemClock
from coding_eval.gate import Gate, GateDecision, NightWindow, QuotaBudget
from coding_eval.harbor_agent import (
    AGENT_IMPORT_PATH,
    CONFIG_DIR,
    HOME_TEMPLATE_VARS,
    SCRATCH_ROOT,
    STOP_FILE,
    Admission,
    AgentConfig,
    ConfigurationError,
    DataPaths,
    ProbeStateFile,
    RunDirs,
    check_configuration,
    load_agent_config,
    mcp_python,
)
from coding_eval.mini_prompts import load_mini_prompts
from coding_eval.outcome import PILOT_PREFIX, Reconciliation, reconcile

__all__ = ["AGENT_TIMEOUT_SEC", "HARBOR", "main", "preflight"]

# Harbor's limit for one trial's agent (R54). Harbor counts the time a trial is held against it,
# and holds repeat (each night outside the window, a week at the weekly cap), so it must never be
# what ends a trial: the agent counts the 8 hours of active time itself (spec section 10). 30
# days is a sentinel past any run, not a margin on a measured value.
AGENT_TIMEOUT_SEC = 30 * 24 * 3600

# The Harbor of this environment (the tests put a stand-in here).
HARBOR = Path(sys.prefix) / "bin" / "harbor"

PILOT_TASKS = 2
_POLL_SEC = 2.0  # how often a running Harbor job is looked at for the stop file
_CATALOG_TIMEOUT_SEC = 120


def preflight(cond: Condition) -> list[str]:
    """The pre-flight of Task 12 (contamination and the rest): the problems found, [] if none.

    Called once per `run`, after the Codex home is written, before Harbor starts. Until Task 12
    fills it, it finds nothing.
    """
    return []


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="coding-eval",
        description="Run TB4 software tasks through subscription CLIs as mini-swe-agent.",
    )
    parser.add_argument(
        "--config-dir",
        type=Path,
        default=CONFIG_DIR,
        help="the directory of conditions.toml, run.toml, tasks.toml, prices.toml",
    )
    commands = parser.add_subparsers(dest="command", required=True)
    run_parser = commands.add_parser("run", help="run a condition's tasks that are still to run")
    run_parser.add_argument("--condition", required=True, help="a condition id of conditions.toml")
    run_parser.add_argument("--tasks", help="comma-separated task names (default: all)")
    run_parser.add_argument(
        "--pilot", action="store_true", help="the wiring check: a few tasks, once each"
    )
    run_parser.add_argument(
        "--scratch-root", type=Path, default=SCRATCH_ROOT, help=argparse.SUPPRESS
    )
    commands.add_parser("status", help="quota, holds and the pairs left, per provider")
    args = parser.parse_args(argv)
    try:
        if args.command == "run":
            return _run(args)
        return _status(args)
    except ConfigurationError as error:
        print(f"coding-eval: {error}", file=sys.stderr)
        return 2


# --- run ---------------------------------------------------------------------------------------


def _run(args: argparse.Namespace) -> int:
    config = load_agent_config(args.config_dir)
    cond = config.condition(args.condition)
    tasks = _select_tasks(config.tasks, args.tasks, pilot=args.pilot)
    settings = config.settings
    paths = DataPaths(settings.data_root)
    scratch = Path(os.path.abspath(args.scratch_root))
    with contextlib.ExitStack() as locks:
        for name in [f"run-{cond.id}"] + (["run-codex-home"] if cond.cli == "codex" else []):
            if not _try_lock(locks, paths.state / f"{name}.lock"):
                print(
                    f"coding-eval: another `coding-eval run` holds {paths.state / name}.lock "
                    "(one run per condition, and one at a time on the shared Codex home): it is "
                    "already running",
                    file=sys.stderr,
                )
                return 1
        problems: list[str] = []
        if cond.cli == "codex":
            try:
                _write_codex_home(config, cond, scratch)
            except ConfigurationError as error:
                problems.append(str(error))
        problems += check_configuration(config, cond, scratch)
        problems += _dataset_problems(paths, config.tasks, tasks)
        if not problems:
            problems += preflight(cond)
        if problems:
            for problem in problems:
                print(f"coding-eval: {problem}", file=sys.stderr)
            return 1
        if args.pilot:
            to_run = tasks
        else:
            before = _reconcile(config, cond, tasks)
            _print_reconciliation(cond, before, "before the job")
            to_run = [pair.task for pair in before.to_run()]
        if not to_run:
            print(f"{cond.id}: nothing to run")
            return 0
        return _run_job(config, cond, to_run, scratch, pilot=args.pilot)


def _select_tasks(task_set: TaskSet, given: str | None, *, pilot: bool) -> list[str]:
    known = list(task_set.tasks)
    if given is None:
        return known[:PILOT_TASKS] if pilot else known
    names = {name.strip() for name in given.split(",") if name.strip()}
    unknown = sorted(names - set(known))
    if unknown or not names:
        raise ConfigurationError(
            f"--tasks names {', '.join(unknown) or 'no task'}, not among the tasks of tasks.toml"
        )
    return [task for task in known if task in names]


def _try_lock(stack: contextlib.ExitStack, path: Path) -> bool:
    path.parent.mkdir(parents=True, exist_ok=True)
    handle = stack.enter_context(path.open("a"))
    try:
        fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        return False
    return True  # released when the stack closes the file


def _write_codex_home(config: AgentConfig, cond: Condition, scratch: Path) -> None:
    """`codex debug models` with the pinned binary, then `write_codex_home` with that catalog."""
    settings = config.settings
    paths = DataPaths(settings.data_root)
    home = paths.codex_home
    try:
        dirs = RunDirs.make(scratch)
    except OSError as error:
        raise ConfigurationError(f"cannot make a directory under {scratch}: {error}") from error
    try:
        env = build_env({"CODEX_HOME": str(home)}, process_home=dirs.home)
        try:
            done = subprocess.run(
                [str(settings.codex_binary), "debug", "models"],
                env=env,
                cwd=dirs.cwd,
                stdin=subprocess.DEVNULL,
                capture_output=True,
                timeout=_CATALOG_TIMEOUT_SEC,
                check=False,
            )
        except (OSError, subprocess.TimeoutExpired) as error:
            raise ConfigurationError(f"`codex debug models` could not run: {error}") from error
        if done.returncode != 0:
            stderr = done.stderr.decode("utf-8", errors="replace").strip()[-500:]
            raise ConfigurationError(
                f"`codex debug models` ended with exit code {done.returncode}: {stderr}"
            )
        try:
            catalog = json.loads(done.stdout)
        except ValueError as error:
            raise ConfigurationError(f"`codex debug models` printed no JSON: {error}") from error
        paths.state.mkdir(parents=True, exist_ok=True)
        catalog_path = paths.state / "codex-models.json"
        write_text_atomic(catalog_path, json.dumps(catalog, indent=2) + "\n")
        try:
            write_codex_home(
                home,
                cond,
                mcp_python(),
                prompts=load_mini_prompts(HOME_TEMPLATE_VARS),
                base_catalog=catalog_path,
            )
        except (OSError, ValueError) as error:
            raise ConfigurationError(f"cannot write the Codex home {home}: {error}") from error
    finally:
        dirs.remove()


def _dataset_problems(paths: DataPaths, task_set: TaskSet, tasks: Sequence[str]) -> list[str]:
    """The pinned TB4 copy (R56): at the commit of tasks.toml, with every task to run."""
    dataset = paths.dataset(task_set)
    if not dataset.is_dir():
        return [f"the pinned TB4 copy {dataset} is missing (R56)"]
    head = _git_head(dataset.parent)
    if head != task_set.commit:
        return [
            f"the TB4 copy {dataset.parent} is at {head or 'an unreadable commit'}, but tasks.toml "
            f"pins {task_set.commit} (R56)"
        ]
    return [
        f"the task {task} is not in the TB4 copy {dataset}"
        for task in tasks
        if not (dataset / task / "task.toml").is_file()
    ]


def _git_head(repository: Path) -> str | None:
    """The commit a checkout's HEAD names, read from .git (a detached HEAD, a loose or a packed
    ref). This does not see changes in the working tree."""
    git = repository / ".git"
    try:
        head = (git / "HEAD").read_text(encoding="utf-8").strip()
        if not head.startswith("ref: "):
            return head
        ref = head[len("ref: ") :]
        loose = git / ref
        if loose.is_file():
            return loose.read_text(encoding="utf-8").strip()
        for line in (git / "packed-refs").read_text(encoding="utf-8").splitlines():
            parts = line.split()
            if len(parts) == 2 and parts[1] == ref and not line.startswith("#"):
                return parts[0]
    except OSError:
        return None
    return None


def _reconcile(config: AgentConfig, cond: Condition, tasks: Sequence[str]) -> Reconciliation:
    settings = config.settings
    paths = DataPaths(settings.data_root)
    try:
        runs = paths.ledger().runs()
    except ValueError as error:
        raise ConfigurationError(f"the ledger cannot be read: {error}") from error
    return reconcile(cond.id, tasks, paths.jobs, runs, settings.invalid_retry_limit)


def _print_reconciliation(cond: Condition, result: Reconciliation, when: str) -> None:
    decided = result.decided()
    passed = sum(1 for pair in decided if pair.outcome == "pass")
    print(
        f"{cond.id} {when}: {len(decided)} decided ({passed} pass, {len(decided) - passed} fail), "
        f"{len(result.to_run())} to run, {len(result.excluded())} excluded"
    )
    for pair in result.excluded():
        reasons = ", ".join(attempt.reason for attempt in pair.attempts if attempt.counts)
        print(f"  excluded: {pair.task} ({pair.counted_invalid} invalid runs: {reasons})")
    again = [pair for pair in result.to_run() if pair.attempts]
    for pair in again:
        print(f"  to run again: {pair.task} (last: {pair.attempts[-1].reason})")


def _job_name(paths: DataPaths, cond: Condition, tz: str, *, pilot: bool) -> str:
    day = datetime.now(ZoneInfo(tz)).date().isoformat()
    base = f"{PILOT_PREFIX if pilot else ''}{cond.id}-{day}"
    name, n = base, 1
    while (paths.jobs / name).exists() or (paths.state / "jobs" / f"{name}.json").exists():
        n += 1
        name = f"{base}-{n}"
    return name


def _run_job(
    config: AgentConfig, cond: Condition, tasks: Sequence[str], scratch: Path, *, pilot: bool
) -> int:
    settings = config.settings
    paths = DataPaths(settings.data_root)
    job_name = _job_name(paths, cond, settings.tz, pilot=pilot)
    job_file = paths.state / "jobs" / f"{job_name}.json"
    job_file.parent.mkdir(parents=True, exist_ok=True)
    agent = {"import_path": AGENT_IMPORT_PATH, "override_timeout_sec": AGENT_TIMEOUT_SEC}
    write_text_atomic(job_file, json.dumps({"agents": [agent]}, indent=2) + "\n")
    argv = [str(HARBOR), "run", "-c", str(job_file), "-p", str(paths.dataset(config.tasks))]
    for task in tasks:
        argv += ["-i", task]
    argv += ["--ak", f"condition={cond.id}", "--ak", f"config_dir={config.directory.resolve()}"]
    if scratch != SCRATCH_ROOT:
        argv += ["--ak", f"scratch_root={scratch}"]
    argv += ["--env", "docker", "--n-concurrent", str(settings.concurrency), "-k", "1"]
    argv += ["-o", str(paths.jobs), "--job-name", job_name]
    print(f"{cond.id}: {len(tasks)} tasks in the Harbor job {paths.jobs / job_name}")
    print("  " + " ".join(argv))
    sys.stdout.flush()
    returncode, stop = _supervise(argv, paths.jobs / job_name)
    if not pilot:
        _print_reconciliation(cond, _reconcile(config, cond, tasks), "after the job")
    if stop is not None:
        print(
            f"coding-eval: the job was stopped by a configuration error in {stop.get('run_id')}: "
            f"{stop.get('error')}",
            file=sys.stderr,
        )
        return 1
    if returncode != 0:
        print(f"coding-eval: harbor ended with exit code {returncode}", file=sys.stderr)
        return returncode if returncode > 0 else 1
    return 0


def _supervise(argv: list[str], job_dir: Path) -> tuple[int, dict[str, Any] | None]:
    """Run Harbor to its end; stop it once the job's stop file appears. (returncode, stop)."""
    process = subprocess.Popen(argv)  # same process group: a Ctrl-C reaches Harbor too
    stopping = False

    def forward(signum: int, frame: Any) -> None:
        with contextlib.suppress(ProcessLookupError):
            process.send_signal(signal.SIGTERM)

    def wait_for_harbor(signum: int, frame: Any) -> None:
        pass  # Harbor got the terminal's Ctrl-C itself: wait for it to end its trials

    with _signal_handlers({signal.SIGTERM: forward, signal.SIGINT: wait_for_harbor}):
        while True:
            try:
                returncode = process.wait(timeout=_POLL_SEC)
                break
            except subprocess.TimeoutExpired:
                pass
            if not stopping and (job_dir / STOP_FILE).exists():
                stopping = True
                with contextlib.suppress(ProcessLookupError):
                    process.send_signal(signal.SIGTERM)  # Harbor cancels its trials cleanly
    return returncode, _read_stop(job_dir)


@contextlib.contextmanager
def _signal_handlers(handlers: dict[int, Any]) -> Iterator[None]:
    previous = {signum: signal.signal(signum, handler) for signum, handler in handlers.items()}
    try:
        yield
    finally:
        for signum, handler in previous.items():
            signal.signal(signum, handler)


def _read_stop(job_dir: Path) -> dict[str, Any] | None:
    try:
        value = json.loads((job_dir / STOP_FILE).read_text(encoding="utf-8"))
    except FileNotFoundError:
        return None
    except (OSError, ValueError):
        return {"error": f"{job_dir / STOP_FILE} exists but cannot be read"}
    return value if isinstance(value, dict) else {"error": str(value)}


# --- status ------------------------------------------------------------------------------------


def _status(args: argparse.Namespace, out: IO[str] | None = None) -> int:
    stream = out or sys.stdout
    config = load_agent_config(args.config_dir)
    settings = config.settings
    paths = DataPaths(settings.data_root)
    tz = ZoneInfo(settings.tz)
    now = SystemClock().now()
    providers: dict[str, list[Condition]] = {}
    for cond in config.conditions.values():
        providers.setdefault(cond.provider, []).append(cond)
    for provider, conds in providers.items():
        budget = QuotaBudget(
            paths.quota_state(provider), provider, settings.weekly_cap_points, None
        )
        print(provider, file=stream)
        try:
            points = budget.points_used_this_week()
            week_end = budget.week_ends_at()
        except ValueError as error:
            print(f"  quota state: {error}", file=stream)
            continue
        if week_end is None:
            print(
                f"  week: no reading yet (cap {settings.weekly_cap_points:.1f} points)", file=stream
            )
        elif now >= week_end:
            print(
                f"  week: the stored week ended at {_local(week_end, tz)}; the next reading "
                f"starts a new one (cap {settings.weekly_cap_points:.1f} points)",
                file=stream,
            )
        else:
            print(
                f"  week: {points:.1f} of {settings.weekly_cap_points:.1f} points used; resets "
                f"{_local(week_end, tz)}",
                file=stream,
            )
        decision = _admission_decision(config, provider, conds, now)
        if decision.allowed:
            print("  now: a trial would be admitted", file=stream)
        else:
            until = _local(decision.resume_at, tz) if decision.resume_at else "unknown"
            print(f"  now: held ({decision.reason}) until {until}", file=stream)
        probe = ProbeStateFile(paths.probe_state(provider)).read()
        if probe.last_probe_at is None:
            print("  last probe: none", file=stream)
        else:
            found = "a reading" if probe.last_probe_ok else "no reading"
            print(f"  last probe: {_local(probe.last_probe_at, tz)} ({found})", file=stream)
        for cond in conds:
            result = _reconcile(config, cond, list(config.tasks.tasks))
            print(
                f"  {cond.id}: {len(result.decided())} decided, {len(result.to_run())} to run, "
                f"{len(result.excluded())} excluded",
                file=stream,
            )
            for pair in result.excluded():
                print(
                    f"    excluded: {pair.task} ({pair.counted_invalid} invalid runs)", file=stream
                )
    return 0


def _admission_decision(
    config: AgentConfig, provider: str, conds: Sequence[Condition], now: datetime
) -> GateDecision:
    """What the admission of a trial of `provider` would decide now (no probe is made)."""
    settings = config.settings
    paths = DataPaths(settings.data_root)
    state = paths.quota_state(provider)
    codex = any(cond.cli == "codex" for cond in conds)
    run_cap = settings.codex_weekly_run_cap if codex else None
    admission = Admission(
        gate=Gate(
            NightWindow(settings.night_start, settings.night_end, settings.tz),
            QuotaBudget(state, provider, settings.weekly_cap_points, None),
        ),
        budget=QuotaBudget(state, provider, settings.weekly_cap_points, run_cap),
        probes=ProbeStateFile(paths.probe_state(provider)),
        probe=None,
        probe_lock=paths.probe_lock(provider),
        ledger=paths.ledger(),
        settings=settings,
        clock=SystemClock(),
    )
    return admission.decide(now)


def _local(moment: datetime, tz: ZoneInfo) -> str:
    return moment.astimezone(tz).isoformat(timespec="minutes")


if __name__ == "__main__":
    sys.exit(main())
