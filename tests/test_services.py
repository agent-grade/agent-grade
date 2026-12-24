import copy

import pytest

from agent_grade import services

LISTED = services.load()
CHECKBOX = next(s for s in LISTED if s["id"] == "checkbox")


def test_a_country_reads_its_needs_from_the_services_that_serve_it():
    found = services.for_country(LISTED, "UA")
    assert found.keys() == services.NEEDS and all(2 <= len(listed) <= 4 for listed in found.values())


def test_a_service_of_two_countries_is_one_file_and_says_what_holds_everywhere_once():
    montenegro = services.for_country(LISTED, "ME")
    assert montenegro.keys() == services.NEEDS
    telegram = next(s for s in montenegro["message to the owner's phone"] if s["id"] == "telegram-bot-api")
    assert telegram["markets"].keys() == {"UA", "ME"} and telegram["price"]["sentence"].startswith("Free")
    assert all("price" not in market and market["limits"] == [] for market in telegram["markets"].values())


def test_one_service_can_meet_two_needs():
    both = {**CHECKBOX, "needs": ["fiscal receipts", "message to the customer"]}
    assert services.check(both) == []
    assert services.for_country([both], "UA").keys() == {"fiscal receipts", "message to the customer"}


@pytest.mark.parametrize("damage, problem", [
    (lambda s: s.pop("what"), "no what"),
    (lambda s: s["markets"]["UA"]["serves"].pop("quote"), "UA: serves.quote missing"),
    (lambda s: s["markets"]["UA"]["price"].pop("quote"), "UA: price.quote missing"),
    (lambda s: s["markets"]["UA"]["price"].pop("sentence"), "UA: price: no sentence"),
    (lambda s: s["markets"]["UA"]["limits"][0].pop("quote"), "UA: limit 1.quote missing"),
    (lambda s: s.update(limits=[{"text": "Only on weekdays."}]), "everywhere: limit 1.source missing"),
    (lambda s: s.update(price={"sentence": "Free."}), "everywhere: price.source missing"),
    (lambda s: s.update(needs=["hosting"]), "needs are not among"),
    (lambda s: s["urls"].update(docs="wiki"), "urls.docs is not an https URL"),
])
def test_a_service_without_its_evidence_is_refused(damage, problem):
    service = copy.deepcopy(CHECKBOX)
    damage(service)
    assert any(p.startswith(problem) for p in services.check(service))
