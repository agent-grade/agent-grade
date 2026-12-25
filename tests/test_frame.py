import copy
import json
import os
import signal
import subprocess
import sys
import time
from functools import partial
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Thread

import pytest

from agent_grade import check, frame, price

from in_a_child import (DiesOnArrival, Judge, at_once, hang, judge_then_hang, learn, leave, nothing,
                        start_a_stubborn_process, to_the_site, write_as_answer)
from test_manifest import TAKER

BRIEFLY = partial(frame.alone, seconds=6)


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
    (hang, "stopped after 1 seconds"), (leave, "ended with exit code 3"), (partial(write_as_answer, said=b"\x80\x04 half", code=5), "ended with exit code 5"),
    (partial(write_as_answer, said=b"", code=0), "gave no readable answer"),
    (partial(write_as_answer, said=b"\x80\x04]q\x00.", code=0), "gave no readable answer"),
    (partial(write_as_answer, said=b"\x80\x04K\x01K\x02\x86.", code=0), "gave no readable answer"),
    (partial(learn, answer=float("nan")), "failed with ValueError"), (partial(learn, answer=object), "failed with TypeError")])
def test_work_that_hangs_dies_or_cannot_be_written_is_lost_with_its_reason(work, reason):
    with pytest.raises(frame.Lost, match=reason):
        frame.alone(work, check.Client(), seconds=1)


def test_a_child_that_dies_at_its_start_is_lost():
    with pytest.raises(frame.Lost, match="ended with exit code 4"):
        frame.alone(learn, check.Client(), DiesOnArrival())


def gone(pids):
    left = [int(pid) for pid in pids.read_text().split()]
    for _ in range(100):
        left = [pid for pid in left if subprocess.run(["ps", "-p", str(pid)], capture_output=True).returncode == 0]
        if len(left) == 0:
            return True
        time.sleep(0.05)
    return False


@pytest.mark.parametrize("then", [nothing, leave, hang])
def test_nothing_the_work_started_outlives_it(then, tmp_path):
    try:
        frame.alone(start_a_stubborn_process, check.Client(), tmp_path / "pids", then, seconds=3)
    except frame.Lost:
        pass
    assert gone(tmp_path / "pids")


def test_nothing_the_work_started_outlives_the_parent(tmp_path):
    pids = tmp_path / "pids"
    code = "import sys, pathlib; from in_a_child import wait_for_it; wait_for_it(pathlib.Path(sys.argv[1]))"
    parent = subprocess.Popen([sys.executable, "-c", code, str(pids)], env={**os.environ, "PYTHONPATH": os.path.dirname(__file__)})
    while not (pids.exists() and pids.read_text()):
        time.sleep(0.05)
    parent.kill()
    parent.wait()
    assert gone(pids)


def test_time_in_which_the_machine_did_not_run_us_is_not_counted():
    code = "from agent_grade import check, frame; from in_a_child import sleep; print(frame.alone(sleep, check.Client(), 3, seconds=2))"
    parent = subprocess.Popen([sys.executable, "-c", code], env={**os.environ, "PYTHONPATH": os.path.dirname(__file__)},
                              stdout=subprocess.PIPE, text=True)
    time.sleep(1)
    parent.send_signal(signal.SIGSTOP)
    time.sleep(3)
    parent.send_signal(signal.SIGCONT)
    assert parent.communicate()[0] == "done\n"


def test_a_file_is_written_whole_or_not_at_all(tmp_path):
    out = tmp_path / "night.json"
    frame.write(out, {"a": 1})
    with pytest.raises(TypeError):
        frame.write(out, {"a": object()})
    assert json.loads(out.read_text()) == {"a": 1} and list(tmp_path.iterdir()) == [out]


def test_a_write_cut_short_leaves_nothing_that_passes_for_a_night(tmp_path):
    code = ("import resource, signal, sys, pathlib; from agent_grade import frame; signal.signal(signal.SIGXFSZ, signal.SIG_IGN);"
            "resource.setrlimit(resource.RLIMIT_FSIZE, (1000, 1000)); frame.write(pathlib.Path(sys.argv[1]), 'x' * 5000)")
    done = subprocess.run([sys.executable, "-c", code, str(tmp_path / "2026-11-07.json")], capture_output=True, text=True)
    assert "OSError" in done.stderr and list(tmp_path.iterdir()) == []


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
    assert night["lost"] == {
        "drip": "stopped after 6 seconds", "broken": "failed with ValueError",
        "endless": "; ".join(f"https://endless.example/{slot} is longer than 20000000 bytes" for slot in ("docs", "pricing"))}
    for name in ("drip", "broken"):
        told = json.dumps(night["providers"][name])
        assert told.count('"unreadable"') == 12 and night["lost"][name] in told
    assert night["providers"]["endless"]["urls"]["docs"]["note"] == "longer than 20000000 bytes"
    alone = check.run(client, [provider("good")], "2026-11-07", {}, frame.here)
    assert "lost" not in alone and night["providers"]["good"]["checks"] == alone["providers"]["good"]["checks"]
    assert night["providers"]["good"]["urls"]["docs"]["status"] == "ok"


def test_each_bad_provider_costs_only_its_own_line_of_the_prices(client, tmp_path):
    judge = Judge({"fits_one_sentence": True, "sentence": "1.3%.", "why_not": None, "excerpts": ["1.3% per payment"]})
    night = price.run(client, judge, [provider(n) for n in ("drip", "good")], "2026-11-07", tmp_path, BRIEFLY)
    assert night["lost"] == {"drip": "stopped after 6 seconds"}
    assert night["providers"]["good"]["judgment"]["excerpts_found_on_page"] is True
    assert night["providers"]["drip"] == {
        "url": "https://drip.example/pricing", "status": "unreadable", "fits_one_sentence": None,
        "note": "our reading of this page stopped after 6 seconds"}


def test_what_was_paid_before_a_loss_is_kept_and_counted(client, tmp_path, monkeypatch):
    judge = Judge({"fits_one_sentence": True, "sentence": "1.3%.", "why_not": None, "excerpts": []})
    monkeypatch.setattr(price, "price", judge_then_hang)
    monkeypatch.setattr("in_a_child.price.price", price.price)
    night = price.run(client, judge, [provider("good")], "2026-11-07", tmp_path, BRIEFLY)
    assert "good" in night["lost"] and night["cost_usd_this_run"] == 0.00005 and len(list(tmp_path.iterdir())) == 1


def test_where_no_traceback_can_be_printed_neither_the_answer_nor_its_cost_is_lost(client, tmp_path):
    (tmp_path / "file").write_text("")
    judge = Judge({"fits_one_sentence": True, "sentence": "1.3%.", "why_not": None, "excerpts": []})
    kept, closed = os.dup(2), os.open(os.devnull, os.O_RDONLY)
    os.dup2(closed, 2)
    try:
        prices = price.run(client, judge, [provider("good")], "2026-11-07", tmp_path / "file" / "cache", BRIEFLY)
        checks = check.run(client, [provider("broken")], "2026-11-07", {}, BRIEFLY)
    finally:
        os.dup2(kept, 2)
        os.close(kept)
        os.close(closed)
    assert prices["providers"]["good"]["fits_one_sentence"] is True and prices["cost_usd_this_run"] == 0.00005
    assert "could not be stored" in prices["lost"]["good"] and checks["lost"] == {"broken": "failed with ValueError"}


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
