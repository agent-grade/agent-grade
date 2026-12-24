import json
import multiprocessing
import signal
import traceback
from collections.abc import Callable
from typing import Any

SECONDS = 180
GRACE = 30
SPAWN = multiprocessing.get_context("spawn")


class Lost(Exception):
    pass


def here(work: Callable, *args: Any) -> Any:
    try:
        return work(*args)
    except Lost:
        raise
    except Exception as error:
        traceback.print_exc()
        raise Lost(f"failed with {type(error).__name__}") from error


def alone(work: Callable, client: Any, *args: Any, seconds: int = SECONDS) -> Any:
    ours, theirs = SPAWN.Pipe(duplex=False)
    child = SPAWN.Process(target=_child, args=(theirs, seconds, work, client, *args))
    before = signal.signal(signal.SIGALRM, _give_up)
    signal.alarm(seconds + GRACE)
    try:
        child.start()
        theirs.close()
        found, after = ours.recv()
        child.join()
    except (EOFError, OSError):
        child.join()
        raise Lost(f"stopped after {seconds} seconds" if child.exitcode == -signal.SIGALRM else
                   f"ended with exit code {child.exitcode}") from None
    finally:
        signal.alarm(0)
        signal.signal(signal.SIGALRM, before)
    vars(client).update((name, value) for name, value in vars(after).items() if not callable(value))
    if isinstance(found, Lost):
        raise found
    return found


def _give_up(*_: Any) -> None:
    raise Lost("never started or never ended")


def _child(out, seconds: int, work: Callable, client: Any, *args: Any) -> None:
    signal.alarm(seconds)  # the kernel ends the process even inside a regex, and also when the parent is gone
    try:
        found = here(_writable, work, client, *args)
    except Lost as lost:
        found = lost
    out.send((found, client))


def _writable(work: Callable, *args: Any) -> Any:
    found = work(*args)
    json.dumps({"providers": {"": found}}, indent=2, sort_keys=True, allow_nan=False)
    return found


def told(results: dict) -> str:
    return "".join(f"; lost {name}: {reason}" for name, reason in results.get("lost", {}).items())
