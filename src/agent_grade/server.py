import gzip
import http.client
import json
import shutil
import tarfile
import tempfile
import urllib.request
import zlib
from datetime import date
from pathlib import Path
from typing import Annotated, Any, Literal

from mcp.server import MCPServer
from mcp.types import ToolAnnotations
from pydantic import Field

from . import manifest

DATA = manifest.PROVIDERS.parent
ARCHIVE = "https://codeload.github.com/agent-grade/agent-grade/tar.gz/refs/heads/main"
COPIES = Path.home() / ".cache" / "agent-grade"
RECORDS = "https://github.com/agent-grade/agent-grade/blob/main/data/payments"
MEASURED = ", ".join(f"{name} ({code})" for code, name in manifest.COUNTRIES.items())
METHOD = "https://github.com/agent-grade/agent-grade/blob/main/METHOD.md"
HOW_TO_READ = (
    "Alphabetical, not ranked, no overall score. A provider that is not listed was not measured for this country, "
    "unless it is named under `needs_a_newer_version_of_this_tool`: this version cannot read its record. "
    "`why` is what the listing rests on, with any limit on the kind of business: check it against what the owner "
    "sells. `why`, `sole_trader` and `company` were read from the pages they cite; they carry no date and are not "
    "read again every night. There 'not found' means no line answers it, not 'no', so ask the provider before relying "
    "on it. Elsewhere 'not found' means nothing was at that address or none is recorded. null means not measured or "
    "no value; a `status` or `note` beside it says why. A model judged the price and wrote its sentence or its "
    "`why_not`, except where the page states no number. A model wrote `first_request_from_docs_alone` from the docs "
    "page and another call judged it; nobody sent it. `registry_name_matches` are MCP registry entries matched by "
    f"name; we did not check who publishes them. Method: {METHOD}")

server = MCPServer(
    "agent-grade",
    website_url="https://agent-grade.com",
    instructions="Dated measurements of the providers a small business can use, by the country it is registered in. "
                 f"Measured when this version was made: accepting card payments online in {MEASURED}.",
)


@server.tool(annotations=ToolAnnotations(read_only_hint=True, open_world_hint=False))
def find_provider(
    country: Annotated[str, Field(description="Where the business is registered: an ISO 3166 alpha-2 code or the "
                                              f"English name. Measured when this version was made: {MEASURED}; "
                                              "others may have been added since, so ask for any country.")],
    task: Annotated[Literal["accept card payments online"],
                    Field(description="What the business needs a provider for.")] = "accept card payments online",
) -> dict[str, Any]:
    """Find the measured providers for a task in the country where a small business is registered.

    Use it before choosing a payment provider for a shop, a booking page or an order form: Stripe, for one, does not
    take businesses in every country. For each provider it returns whether it takes a sole trader and a company
    there, with the source; its price in one sentence, or why there is none; its docs and sign-up links; what the
    latest checks of its docs and API found; and whether a model could write a first request from its docs alone.
    It also returns the receipt the seller must issue for a card payment. Checks, prices, model runs and receipts carry their dates.
    """
    return find(country, task, data_folder())


def data_folder(clone: Path = DATA, copies: Path = COPIES) -> Path:
    if clone.is_dir():
        return clone
    today = copies / date.today().isoformat()
    if not today.is_dir():
        try:
            download(today)
        except OSError:
            older = sorted(copies.glob("20*"))
            if not older:
                raise
            return older[-1]
        for copy in copies.glob("20*"):
            if copy != today:
                shutil.rmtree(copy, ignore_errors=True)
    return today


def download(folder: Path) -> None:
    folder.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=folder.parent) as scratch:
        packed = Path(scratch) / "main.tar.gz"
        try:
            with urllib.request.urlopen(ARCHIVE, timeout=30) as reply, packed.open("wb") as out:
                shutil.copyfileobj(reply, out)
            with gzip.open(packed) as whole:
                while whole.read(1 << 20):
                    pass
            with tarfile.open(packed) as archive:
                archive.extractall(scratch, filter="data")
            next(Path(scratch).glob("*/data/payments")).rename(folder)
        except (OSError, EOFError, zlib.error, http.client.HTTPException, tarfile.TarError, StopIteration) as error:
            raise OSError(f"could not download the data from {ARCHIVE}: {error!r}") from error


def countries(data: Path) -> dict[str, str]:
    return json.loads((data / "countries.json").read_text())


def readable(data: Path) -> tuple[list[dict], list[dict]]:
    if data == DATA:
        return manifest.load(data / "providers"), []
    read, newer = [], []
    for path in sorted((data / "providers").glob("*.json")):
        provider = json.loads(path.read_text())
        (newer if manifest.check(provider) else read).append(provider)
    return read, newer


def find(country: str, task: str, data: Path = DATA) -> dict[str, Any]:
    wanted = country.strip().casefold()
    names = countries(data)
    code = next((c for c, name in names.items()
                 if wanted in (c.casefold(), name.casefold(), f"{name} ({c})".casefold())), None)
    if code is None:
        return {"task": task, "country": country, "measured": False,
                "note": "No measured country matches this, which says nothing about who serves it. "
                        f"Measured: {', '.join(f'{name} ({c})' for c, name in names.items())}."}
    checked, priced, tried = (latest(data / folder) for folder in ("results", "prices", "models"))
    read, newer = readable(data)
    here = [p for p in read if code in p["markets"]]
    unread = [p["name"] for p in newer if code in p.get("markets", {})]
    note = data / "receipts" / f"{code}.json"
    receipts = json.loads(note.read_text()) if note.is_file() else None
    if receipts and manifest.receipts_problems(receipts):
        receipts = None
        unread.append("the receipt notes")
    return {
        "task": task,
        "country": names[code],
        "measured": True,
        "how_to_read": HOW_TO_READ,
        **({"needs_a_newer_version_of_this_tool": unread} if unread else {}),
        "providers": [taker(p, p["markets"][code], checked.get(p["id"]), priced.get(p["id"]), tried.get(p["id"]))
                      for p in here if p["markets"][code]["takes"]],
        "do_not_take_businesses_registered_there": [
            {"name": p["name"], "why": p["markets"][code]["why"], "source": p["markets"][code]["evidence"]["source"]}
            for p in here if not p["markets"][code]["takes"]],
        "receipt_the_seller_must_issue": receipt(receipts),
        "attribution": f"Agent-Grade (agent-grade.com), checks measured {max(c['date'] for c in checked.values())}",
    }


def latest(folder: Path) -> dict[str, dict[str, Any]]:
    found = {}
    for path in sorted(folder.glob("*.json")):
        night = json.loads(path.read_text())
        providers = night["r1"]["providers"] if "r1" in night else night["providers"]
        found.update({id_: {"date": night["date"], **entry} for id_, entry in providers.items()})
    return found


def taker(provider: dict, market: dict, checked: dict | None, priced: dict | None, tried: dict | None) -> dict[str, Any]:
    return {
        "name": provider["name"],
        "kind": provider["kind"],
        "why": market["why"],
        "source": market["evidence"]["source"],
        "sole_trader": _present(market["sole_trader"], "answer", "source", "english"),
        "company": _present(market["company"], "answer", "source", "english"),
        "price": price(priced),
        "links": {slot: _present((checked or provider)["urls"][slot], "url", "status", "note")
                  for slot in manifest.URL_SLOTS},
        "checks": checked and checks(checked),
        "first_request_from_docs_alone": tried and _present(tried, "date", "status", "correct", "errors",
                                                            "excerpts_found_on_page", "page", "note"),
        "record": f"{RECORDS}/providers/{provider['id']}.json",
    }


def checks(checked: dict) -> dict[str, Any]:
    found = checked["checks"]
    return {"date": checked["date"], **found,
            "mcp": {"registry_name_matches" if k == "servers" else k: v for k, v in found["mcp"].items()},
            "probe": {k: v for k, v in found["probe"].items() if k != "error"}}


def price(priced: dict | None) -> dict[str, Any] | None:
    if priced is None:
        return None
    judged = priced.get("judgment", {})
    return {"fits_one_sentence": priced["fits_one_sentence"],
            **_present({**priced, "sentence": judged.get("sentence"),
                        "why_not": priced.get("why_not") or judged.get("why_not"),
                        "excerpts_found_on_page": judged.get("excerpts_found_on_page")},
                       "date", "sentence", "why_not", "excerpts_found_on_page", "url", "status", "note")}


def receipt(note: dict | None) -> dict[str, Any] | None:
    return note and {
        **_present(note, "checked", "summary", "open_questions"),
        "services": [_present(service, "name", "what", "source", "official_list") for service in note["services"]],
        "record": f"{RECORDS}/receipts/{note['country']}.json",
    }


def _present(entry: dict, *keys: str) -> dict[str, Any]:
    return {key: entry[key] for key in keys if entry.get(key) is not None}


def main() -> None:
    server.run()
