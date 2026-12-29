import json
from datetime import date
from pathlib import Path

from . import manifest

SERVICES = manifest.PROVIDERS.parents[1] / "services"
NEEDS = {"fiscal receipts", "message to the owner's phone", "message to the customer", "online booking", "delivery",
         "domain name"}


def load(root: Path = SERVICES) -> list[dict]:
    services = []
    for path in sorted(root.glob("*.json")):
        service = json.loads(path.read_text())
        problems = check(service)
        if service.get("id") != path.stem:
            problems.append(f"id {service.get('id')!r} differs from the file name")
        if problems:
            raise ValueError(f"{path.name}: " + "; ".join(problems))
        services.append(service)
    return services


def for_country(services: list[dict], country: str) -> dict[str, list[dict]]:
    return {need: found for need in sorted(NEEDS)
            if (found := [s for s in services if need in s["needs"] and country in s["markets"]])}


def check(service: dict) -> list[str]:
    problems = _date_problems(service.get("checked")) + _answer_problems("api", service.get("api"))
    problems += [f"no {field}" for field in ("name", "what") if not service.get(field)]
    if not service.get("needs") or not set(service["needs"]) <= NEEDS:
        problems.append(f"needs are not among {sorted(NEEDS)}")
    problems += [f"everywhere: {p}" for p in _claim_problems(service)]
    if not service.get("markets"):
        problems.append("no markets")
    for country, market in (service.get("markets") or {}).items():
        if not manifest.COUNTRY.fullmatch(country):
            problems.append(f"{country}: not an ISO 3166 alpha-2 code")
        for name in ("serves", "sole_trader"):
            problems += [f"{country}: {p}" for p in _answer_problems(name, market.get(name))]
        problems += [f"{country}: {p}" for p in _claim_problems(market)]
    problems += [f"urls.{slot} is not an https URL" for slot, url in (service.get("urls") or {}).items()
                 if not str(url).startswith("https://")]
    return problems


def _answer_problems(name: str, answer: dict | None) -> list[str]:
    answer = answer or {}
    if answer.get("answer") not in manifest.ANSWERS:
        return [f"{name}.answer is not one of {sorted(manifest.ANSWERS)}"]
    return [] if answer["answer"] == "not found" else manifest._evidence_problems(name, answer)


def _claim_problems(entry: dict) -> list[str]:
    problems = manifest._evidence_problems("price", entry["price"]) if "price" in entry else []
    problems += ["price: no sentence"] if "price" in entry and not entry["price"].get("sentence") else []
    for number, limit in enumerate(entry.get("limits", []), 1):
        problems += manifest._evidence_problems(f"limit {number}", limit)
        problems += [] if limit.get("text") else [f"limit {number}: no text"]
    return problems


def _date_problems(day: str | None) -> list[str]:
    try:
        date.fromisoformat(day or "")
    except ValueError:
        return ["checked is not an ISO date"]
    return []
