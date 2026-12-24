import json
import multiprocessing
import signal
import traceback
from collections.abc import Callable
from typing import Any

SECONDS = 180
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
    child.start()
    theirs.close()
    try:
        found, after = ours.recv()
    except EOFError:
        child.join()
        raise Lost(f"stopped after {seconds} seconds" if child.exitcode == -signal.SIGALRM else
                   f"ended with exit code {child.exitcode}") from None
    child.join()
    if isinstance(found, Lost):
        raise found
    vars(client).update((name, value) for name, value in vars(after).items() if not callable(value))
    return found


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
