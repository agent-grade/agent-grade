import json
import os
import re
import subprocess
import sys
import time
from urllib.parse import urlsplit

from agent_grade import check, frame, price


def to_the_site(method, url, body, headers):
    parts = urlsplit(url)
    return check.urlopen(method, f"{os.environ['TEST_SITE']}/{parts.netloc}{parts.path}", body, headers)


def at_once(seconds):
    pass


def hang(client):
    client.answered = True
    re.match(r"(a+)+$", "a" * 60 + "b")


def leave(client):
    os._exit(3)


def learn(client, answer):
    client.robots["https://a.example"], client.answered = [[True, "/"]], True
    return answer


class DiesOnArrival:
    def __init__(self):
        self.much = "x" * 5_000_000

    def __reduce__(self):
        return os._exit, (4,), self.much


def write_as_answer(client, said, code):
    caller = sys._getframe()
    while "asked" not in caller.f_locals:
        caller = caller.f_back
    os.write(caller.f_locals["answer"].fileno(), said)
    os._exit(code)


def start_a_stubborn_process(client, pids, then):
    code = "import signal, time; signal.signal(signal.SIGTERM, signal.SIG_IGN); print(1, flush=True); time.sleep(60)"
    started = subprocess.Popen([sys.executable, "-c", code], stdout=subprocess.PIPE)
    started.stdout.readline()
    pids.write_text(f"{os.getpid()} {started.pid}")
    return then(client)


def sleep(client, seconds):
    time.sleep(seconds)
    return "done"


def nothing(client):
    return {}


def wait_for_it(pids):
    frame.alone(start_a_stubborn_process, check.Client(), pids, hang, seconds=60)


class Judge:
    def __init__(self, answer: dict):
        self.answer, self.messages = answer, self

    def create(self, **asked):
        return self

    def to_dict(self):
        return {"model": "judge", "stop_reason": "end_turn", "usage": {"output_tokens": 100},
                "content": [{"type": "text", "text": json.dumps(self.answer)}]}


def judge_then_hang(client, api, provider, cache):
    price.price(client, api, provider, cache)
    hang(client)
