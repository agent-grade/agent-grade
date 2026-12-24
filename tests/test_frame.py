import copy
import json
import time
from functools import partial
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Thread

import pytest

from agent_grade import check, frame, price

from in_a_child import DiesOnArrival, Judge, at_once, cut_short, hang, learn, leave, to_the_site
from test_manifest import TAKER

BRIEFLY = partial(frame.alone, seconds=4)


class Site(BaseHTTPRequestHandler):
    def do_GET(self):
        host, path = self.path.removeprefix("/").split("/", 1)
        if host == "drip.example" and path == "pricing":
            self.send_response(200)
            self.end_headers()
            while True:
                self.wfile.write(b" ")
                time.sleep(0.1)
        found = path in ("docs", "pricing")
        self.send_response(200 if found else 404)
        self.send_header("content-type", "text/html")
        self.end_headers()
        if host == "endless.example" and found:
            for _ in range(21):
                self.wfile.write(b"x" * 1_000_000)
        self.wfile.write(b"<p>1.3% per payment</p>" if found else b"")

    do_POST = do_GET

    def log_message(self, *args):
        pass


@pytest.fixture
def client(monkeypatch):
    site = ThreadingHTTPServer(("127.0.0.1", 0), Site)
    site.daemon_threads, site.handle_error = True, lambda *args: None
    Thread(target=site.serve_forever, daemon=True).start()
    monkeypatch.setenv("TEST_SITE", f"http://127.0.0.1:{site.server_port}")
    yield check.Client(to_the_site, at_once)
    site.shutdown()


def provider(name):
    found = copy.deepcopy(TAKER)
    for slot, listed in found["urls"].items():
        listed["url"] = f"https://{name}.example/{slot}" if name != "broken" else "https://[broken/" + slot
    return {**found, "id": name}


@pytest.mark.parametrize("work, reason", [
    (hang, "stopped after 1 seconds"), (leave, "ended with exit code 3"), (cut_short, "ended with exit code 5"),
    (partial(learn, answer=float("nan")), "failed with ValueError"), (partial(learn, answer=object), "failed with TypeError")])
def test_work_that_hangs_dies_or_cannot_be_written_is_lost_with_its_reason(work, reason):
    with pytest.raises(frame.Lost, match=reason):
        frame.alone(work, check.Client(), seconds=1)


def test_a_child_that_dies_at_its_start_is_given_up(monkeypatch):
    monkeypatch.setattr(frame, "GRACE", 1)
    with pytest.raises(frame.Lost):
        frame.alone(learn, check.Client(), DiesOnArrival(), seconds=1)


def test_what_a_client_learned_about_a_host_comes_back_even_when_the_work_is_lost():
    client = check.Client()
    with pytest.raises(frame.Lost):
        frame.alone(learn, client, float("nan"))
    assert client.answered
    client = check.Client()
    assert frame.alone(learn, client, {"status": "ok"}) == {"status": "ok"}
    assert client.answered and client.robots == {"https://a.example": [[True, "/"]]} and client.send is check.urlopen


def test_each_bad_provider_costs_only_its_own_line_of_the_checks(client):
    night = check.run(client, [provider(n) for n in ("drip", "broken", "endless", "good")], "2026-11-07", {}, BRIEFLY)
    assert night["lost"] == {"drip": "stopped after 4 seconds", "broken": "failed with ValueError"}
    for name in night["lost"]:
        told = json.dumps(night["providers"][name])
        assert told.count('"unreadable"') == 12 and night["lost"][name] in told
    assert night["providers"]["endless"]["urls"]["docs"]["note"] == "longer than 20000000 bytes"
    alone = check.run(client, [provider("good")], "2026-11-07", {}, frame.here)
    assert "lost" not in alone and night["providers"]["good"]["checks"] == alone["providers"]["good"]["checks"]
    assert night["providers"]["good"]["urls"]["docs"]["status"] == "ok"


def test_each_bad_provider_costs_only_its_own_line_of_the_prices(client, tmp_path):
    judge = Judge({"fits_one_sentence": True, "sentence": "1.3%.", "why_not": None, "excerpts": ["1.3% per payment"]})
    night = price.run(client, judge, [provider(n) for n in ("drip", "good")], "2026-11-07", tmp_path, BRIEFLY)
    assert night["lost"] == {"drip": "stopped after 4 seconds"}
    assert night["providers"]["good"]["judgment"]["excerpts_found_on_page"] is True
    assert night["providers"]["drip"] == {
        "url": "https://drip.example/pricing", "status": "unreadable", "fits_one_sentence": None,
        "note": "our reading of this page stopped after 4 seconds"}


def test_a_later_run_of_one_provider_keeps_the_losses_of_the_others(monkeypatch, tmp_path):
    monkeypatch.setattr(check, "RESULTS", tmp_path / "data" / "payments" / "results")
    check.RESULTS.mkdir(parents=True)
    out = check.RESULTS / f"{check.date.today().isoformat()}.json"
    out.write_text(json.dumps({"providers": {"a": 1, "b": 2}, "lost": {"a": "x", "b": "y"}}))
    monkeypatch.setattr(check.manifest, "load", lambda: [provider("a")])
    monkeypatch.setattr("sys.argv", ["agent-grade-check", "--providers", "a"])
    monkeypatch.setattr(check, "run", lambda client, *rest: setattr(client, "answered", True) or {"providers": {"a": 3}})
    check.main()
    assert json.loads(out.read_text()) == {"providers": {"a": 3, "b": 2}, "lost": {"b": "y"}}
