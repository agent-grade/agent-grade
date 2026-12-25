import json
import os
import pickle
import signal
import subprocess
import sys
import tempfile
import time
import traceback
from collections.abc import Callable
from pathlib import Path
from typing import Any

SECONDS = 330  # 180 for the work; start and libraries took 134 at low priority on a busy machine
CHILD = """import os, signal, sys
if not os.fork():  # ends the whole group once the parent is gone, however busy the work is
    os.read(0, 1)
    os.killpg(0, signal.SIGKILL)
from agent_grade.frame import child
child(int(sys.argv[1]))"""


class Lost(Exception):
    pass


def here(work: Callable, *args: Any) -> Any:
    try:
        return work(*args)
    except Lost:
        raise
    except Exception as error:
        trace()
        raise Lost(f"failed with {type(error).__name__}") from error


def trace() -> None:
    try:
        traceback.print_exc()
    except OSError:
        pass


def alone(work: Callable, client: Any, *args: Any, seconds: float = SECONDS) -> Any:
    with tempfile.TemporaryFile() as asked, tempfile.TemporaryFile() as answer:
        pickle.dump(sys.path, asked)
        pickle.dump((work, client, args), asked)
        asked.seek(0)
        process = subprocess.Popen([sys.executable, "-P", "-c", CHILD, str(asked.fileno())], process_group=0,
                                   stdin=subprocess.PIPE, stdout=answer, pass_fds=[asked.fileno()])
        try:
            code = _wait(process, seconds)
        finally:
            _end(process)
        answer.seek(0)
        try:
            found, after = pickle.load(answer)
            vars(client).update(after)
        except Exception:
            raise Lost(f"stopped after {seconds} seconds" if code is None else
                       f"ended with exit code {code}" if code else "gave no readable answer") from None
    if isinstance(found, Lost):
        raise found
    return found


def child(asked: int) -> None:
    answer = os.fdopen(os.dup(1), "wb")
    os.dup2(2, 1)
    with os.fdopen(asked, "rb") as request:
        sys.path[:] = pickle.load(request)
        work, client, args = pickle.load(request)
    try:
        found = here(_writable, work, client, *args)
    except Lost as lost:
        found = lost
    with answer:
        pickle.dump((found, {name: value for name, value in vars(client).items() if not callable(value)}), answer)


def write(path: Path, record: Any) -> None:
    draft = path.with_suffix(".part")
    try:
        draft.write_text(json.dumps(record, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8", errors="replace")
        draft.replace(path)
    finally:
        draft.unlink(missing_ok=True)


def told(results: dict) -> str:
    return "".join(f"; lost {name}: {reason}" for name, reason in results.get("lost", {}).items())


def _writable(work: Callable, *args: Any) -> Any:
    found = work(*args)
    json.dumps({"providers": {"": found}}, indent=2, sort_keys=True, allow_nan=False)
    return found


def _wait(process: subprocess.Popen, seconds: float) -> int | None:
    while process.poll() is None and seconds > 0:
        before = time.monotonic()
        time.sleep(0.05)
        seconds -= min(time.monotonic() - before, 1)  # a longer pause is a machine too busy to run us, or the child
    return process.returncode


def _end(process: subprocess.Popen) -> None:
    try:
        os.killpg(process.pid, signal.SIGKILL)
    except (ProcessLookupError, PermissionError):
        pass
    process.wait()
    process.stdin.close()
