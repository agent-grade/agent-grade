import json
import sys
from pathlib import Path
from typing import Annotated, Any, Literal

from mcp.server import MCPServer
from mcp.types import ToolAnnotations
from pydantic import Field

from . import manifest

DATA = manifest.PROVIDERS.parent
RECORDS = "https://github.com/agent-grade/agent-grade/blob/main/data/payments"
MEASURED = ", ".join(f"{name} ({code})" for code, name in manifest.COUNTRIES.items())
METHOD = "https://github.com/agent-grade/agent-grade/blob/main/METHOD.md"
HOW_TO_READ = (
    "Listed by name, not ranked, no overall score; a provider not listed here was not measured for this country. "
    "\"Not stated\" means its own pages do not answer it, which is not a no. Who it takes was read from its pages "
    "once and is not read again every night. A model wrote the price lines from the pricing pages. A model also wrote "
    "the first request, from the docs page alone, and another call of the same model judged it; nobody sent it.")

LINKS = {"signup": "sign-up", "docs": "docs", "api_reference": "API reference", "pricing": "pricing"}

server = MCPServer(
    "agent-grade",
    website_url="https://agent-grade.com",
    instructions="Dated measurements of the providers a small business can use, by the country it is registered in. "
                 f"Measured so far: accepting card payments online in {MEASURED}.",
)


@server.tool(annotations=ToolAnnotations(read_only_hint=True, open_world_hint=False))
def find_provider(
    country: Annotated[str, Field(description="Where the business is registered: an ISO 3166 alpha-2 code or the "
                                              f"English name. Measured: {MEASURED}.")],
    task: Annotated[Literal["accept card payments online"],
                    Field(description="What the business needs a provider for.")] = "accept card payments online",
) -> str:
    """Find the measured providers for a task in the country where a small business is registered.

    Use it before choosing a payment provider for a shop, a booking page or an order form: Stripe, for one, does not
    take businesses in every country. For each provider it returns whether it takes a sole trader and a company
    there; its price in one sentence, or why there is none; its docs and sign-up links; and whether a model could
    write a first request from its docs alone. It also returns the receipt the seller must issue for a card payment.
    """
    return find(country, task)


def unmeasured(country: str) -> str:
    return (f"No measured country matches {country!r}, which says nothing about who serves it. "
            f"Measured: {MEASURED}.")


def gather(code: str, data: Path) -> tuple[list[dict], dict[str, dict], dict[str, dict], dict[str, dict]]:
    here = [p for p in manifest.load(data / "providers") if code in p["markets"]]
    return here, *(latest(data / folder) for folder in ("results", "prices", "models"))


def country_code(country: str) -> str | None:
    wanted = country.strip().casefold()
    return next((c for c, name in manifest.COUNTRIES.items()
                 if wanted in (c.casefold(), name.casefold(), f"{name} ({c})".casefold())), None)


def find(country: str, task: str, data: Path = DATA) -> str:
    code = country_code(country)
    if code is None:
        return unmeasured(country)
    here, checked, priced, tried = gather(code, data)
    name = manifest.COUNTRIES[code]
    takers = [taker(p, p["markets"][code], checked.get(p["id"]), priced.get(p["id"]), tried.get(p["id"]))
              for p in here if p["markets"][code]["takes"]]
    refusers = [f"- {p['name']}: {p['markets'][code]['why']}" for p in here if not p["markets"][code]["takes"]]
    note = manifest.load_receipts(data / "receipts").get(code)
    return "\n\n".join([
        f"# {task.capitalize()}: a business registered in {name}",
        "Do this: drop the providers whose limit rules this owner out; tell the owner what is not stated and has to be "
        "asked; plan the receipt below before taking the first payment.",
        "## Providers that may take the business",
        *takers,
        *(["## Do not take a business registered there", "\n".join(refusers)] if refusers else []),
        *([f"## The receipt the seller must issue (read {note['checked']})", note["summary"],
           "Services for it: " + "; ".join(f"{s['name']} {s['source']}" for s in note["services"]) + ".",
           f"Open questions and sources: {RECORDS}/receipts/{code}.json"] if note else []),
        "## How far to trust this", HOW_TO_READ,
        f"Source: Agent-Grade (agent-grade.com). Method: {METHOD}",
    ])


def latest(folder: Path) -> dict[str, dict[str, Any]]:
    found = {}
    for path in sorted(folder.glob("*.json")):
        night = json.loads(path.read_text())
        providers = night["r1"]["providers"] if "r1" in night else night["providers"]
        found.update({id_: {"date": night["date"], **entry} for id_, entry in providers.items()})
    return found


def taker(provider: dict, market: dict, checked: dict | None, priced: dict | None, tried: dict | None) -> str:
    urls = (checked or provider)["urls"]
    links = [f"{label} {urls[slot]['url']}" for slot, label in LINKS.items() if urls[slot].get("url")]
    return "\n".join([
        f"### {provider['name']}",
        market["why"],
        f"- Sole trader: {taken(market['sole_trader'])}. Company: {taken(market['company'])}.",
        f"- Price{dated(priced)}: {price(priced, urls['pricing'].get('url'))}",
        f"- First request from its docs{dated(tried)}: {first_request(tried)}",
        f"- Links: {', '.join(links) or 'none found'}",
        f"- Evidence: {market['evidence']['source']}",
    ])


def taken(answer: dict) -> str:
    return "yes" if answer["answer"] == "yes" else "not stated"


def dated(entry: dict | None) -> str:
    return f" ({entry['date']})" if entry else ""


def price(priced: dict | None, page: str | None) -> str:
    if priced is None:
        return "not measured."
    judged = priced.get("judgment", {})
    if priced["fits_one_sentence"]:
        return judged["sentence"]
    if priced["fits_one_sentence"] is False:
        return "cannot be said in one sentence. " + (priced.get("why_not") or judged["why_not"])
    if priced["status"] == "not found":
        return f"none published. {priced.get('note', '')}".strip()
    if page is None:
        return "our client found no pricing page it can read."
    if priced["status"] == "not judged":
        return "the pricing page was read but not judged; look yourself."
    return "our client could not read the pricing page; look yourself."


def first_request(tried: dict | None) -> str:
    if tried is None:
        return "not measured."
    if tried["status"] != "ok":
        return f"not measured ({tried.get('note') or tried['status']})."
    return "judged correct." if tried["correct"] else "judged wrong."


def main() -> None:
    if not DATA.is_dir():
        sys.exit(f"no data at {DATA}: run agent-grade-mcp from a clone of the repository, which holds the data")
    server.run()
