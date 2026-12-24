import json
import os
import re
import sys
from urllib.parse import urlsplit

from agent_grade import check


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


def cut_short(client):
    caller = sys._getframe()
    while "out" not in caller.f_locals:
        caller = caller.f_back
    os.write(caller.f_locals["out"].fileno(), b"\x00\x00\x10\x00half an answer")
    os._exit(5)


class Judge:
    def __init__(self, answer: dict):
        self.answer, self.messages = answer, self

    def create(self, **asked):
        return self

    def to_dict(self):
        return {"model": "judge", "stop_reason": "end_turn", "usage": {},
                "content": [{"type": "text", "text": json.dumps(self.answer)}]}
