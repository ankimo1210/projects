"""A stand-in for the pinned `claude` and `codex` executables (RunSettings.claude_binary and
codex_binary), for the tests that run the Harbor agent with the production launches
(tests/test_harbor_agent.py, tests/test_harbor_agent_docker.py).

The agent starts the pinned binary with the argv and environment that coding_eval.cli_claude and
coding_eval.cli_codex build. This script reads what tests/fakes/fake_cli.py needs out of them and
then becomes fake_cli.py (exec), which plays the test's scenario. It imports nothing from
coding_eval: it runs as a separate process, like the CLI it stands in for.

    python -I fake_binary.py install <directory>      (the scenario JSON on stdin)

writes `scenario.json` into the directory and two wrappers, `claude` and `codex`, that run this
script with FAKE_BINARY_DIR set to the directory. The wrapper sets the variable itself: a launch's
environment is the allowlist of cli_common.build_env and cannot carry it.

What a wrapper does, by its argv:

- `claude ... --mcp-config <file> ...`: one process of an episode. The bridge's socket is the
  `mini` server's CODING_EVAL_BRIDGE_SOCKET in that file; the session to resume follows --resume.
- `claude ...` without --mcp-config: the quota probe (claude_quota_probe_launch). It prints
  `probe.jsonl` from the directory if the test wrote one, else
  tests/fixtures/claude_stream/quota_probe.jsonl, and exits with the code in `probe.exit` (0
  without it).
- `codex exec ...`: one process of an episode. The socket is in the `-c mcp_servers.mini.env=...`
  override; `codex exec resume <id>` resumes.
- `codex debug models`: prints `catalog.json` from the directory.

The process number fake_cli.py plays is the count of earlier episode launches from the same working
directory: each run has a directory of its own, and a resume starts in the one its session began
in. Every launch is recorded in `launches.jsonl`: the CLI, argv, working directory, stdin, and the
names of the environment variables, never their values (the environment holds the OAuth token).
"""

import fcntl
import json
import os
import shlex
import sys
import tomllib
from pathlib import Path

HERE = Path(__file__).resolve().parent
FAKE_CLI = HERE / "fake_cli.py"
PROBE_FIXTURE = HERE.parent / "fixtures" / "claude_stream" / "quota_probe.jsonl"
SOCKET_ENV = "CODING_EVAL_BRIDGE_SOCKET"


def install(directory: Path, scenario_text: str) -> None:
    directory.mkdir(parents=True, exist_ok=True)
    (directory / "cli").mkdir(exist_ok=True)
    (directory / "scenario.json").write_text(scenario_text, encoding="utf-8")
    script = shlex.quote(str(Path(__file__).resolve()))
    for name in ("claude", "codex"):
        wrapper = directory / name
        wrapper.write_text(
            "#!/bin/sh\n"
            f"FAKE_BINARY_DIR={shlex.quote(str(directory))}\n"
            "export FAKE_BINARY_DIR\n"
            f'exec {shlex.quote(sys.executable)} -I {script} {name} "$@"\n',
            encoding="utf-8",
        )
        wrapper.chmod(0o755)


def record(directory: Path, cli: str, args: list[str], stdin: str, **found: object) -> None:
    entry = {
        "cli": cli,
        "args": args,
        "cwd": os.getcwd(),
        "stdin": stdin,
        "env_names": sorted(os.environ),
        **found,
    }
    with (directory / "launches.jsonl").open("a", encoding="utf-8") as file:
        fcntl.flock(file, fcntl.LOCK_EX)
        file.write(json.dumps(entry) + "\n")


def next_number(directory: Path) -> int:
    """How many episode launches came from this working directory before this one."""
    with (directory / "numbers.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        path = directory / "numbers.json"
        numbers = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
        number = numbers.get(os.getcwd(), 0)
        numbers[os.getcwd()] = number + 1
        path.write_text(json.dumps(numbers), encoding="utf-8")
    return number


def play(directory: Path, socket: str, resume: str | None, stdin: str) -> None:
    """Become fake_cli.py for the next process of this working directory's episode."""
    number = next_number(directory)
    read_end, write_end = os.pipe()  # fake_cli reads its stdin to the end: hand it what came
    os.write(write_end, stdin.encode("utf-8"))
    os.close(write_end)
    os.dup2(read_end, 0)
    os.close(read_end)
    argv = [sys.executable, "-I", str(FAKE_CLI), str(directory / "scenario.json"), str(number)]
    if resume is not None:
        argv += ["--resume", resume]
    env = dict(os.environ, FAKE_CLI_DIR=str(directory / "cli"), **{SOCKET_ENV: socket})
    os.execve(sys.executable, argv, env)


def claude(directory: Path, args: list[str], stdin: str) -> None:
    if "--mcp-config" not in args:  # the quota probe
        record(directory, "claude", args, stdin)
        source = directory / "probe.jsonl"
        sys.stdout.write((source if source.exists() else PROBE_FIXTURE).read_text("utf-8"))
        sys.stdout.flush()
        code = directory / "probe.exit"
        sys.exit(int(code.read_text(encoding="utf-8")) if code.exists() else 0)
    config_path = Path(args[args.index("--mcp-config") + 1])
    server = json.loads(config_path.read_text(encoding="utf-8"))["mcpServers"]["mini"]
    socket = server["env"][SOCKET_ENV]
    record(directory, "claude", args, stdin, socket=socket, mcp_server=server)
    resume = args[args.index("--resume") + 1] if "--resume" in args else None
    play(directory, socket, resume, stdin)


def codex(directory: Path, args: list[str], stdin: str) -> None:
    if args[:2] == ["debug", "models"]:
        record(directory, "codex", args, stdin)
        sys.stdout.write((directory / "catalog.json").read_text(encoding="utf-8"))
        return
    if args[:1] != ["exec"]:
        raise SystemExit(f"fake_binary: unknown codex command {args!r}")
    resume = args[2] if args[1:2] == ["resume"] else None
    override = args[args.index("-c") + 1]
    _, _, value = override.partition("=")
    socket = tomllib.loads(f"env = {value}")["env"][SOCKET_ENV]
    record(directory, "codex", args, stdin, socket=socket)
    play(directory, socket, resume, stdin)


def main() -> None:
    if sys.argv[1] == "install":
        install(Path(sys.argv[2]), sys.stdin.read())
        return
    cli, args = sys.argv[1], sys.argv[2:]
    directory = Path(os.environ["FAKE_BINARY_DIR"])
    stdin = sys.stdin.read()  # to its end: a CLI starts its turn once its stdin is closed
    if cli == "claude":
        claude(directory, args, stdin)
    else:
        codex(directory, args, stdin)


if __name__ == "__main__":
    main()
