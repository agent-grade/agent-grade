import argparse
import hashlib
import io
import json
import os
import re
import sys
import traceback
from datetime import date
from functools import cached_property
from pathlib import Path
from typing import Any

from . import check, frame, manifest

PRICES = manifest.PROVIDERS.parent / "prices"
CACHE = PRICES / "judged"
MODEL = "claude-haiku-5-5"
EFFORT = "low"
RUBRIC_ID = "r6-price-1"
MAX_CHARS = 200_000
MAX_PDF_CHARS = 5_000_000
USD_PER_TOKEN = {"input_tokens": 0.10e-6, "output_tokens": 0.50e-6, "cache_creation_input_tokens": 0.125e-6,
                 "cache_read_input_tokens": 0.01e-6}
RUBRIC = """You read one payment provider's pricing page for Agent-Grade, a catalog that measures how well \
a provider serves an AI agent building a small online shop for a non-technical owner.

The requirement being scored is R6, "a price the agent can say in one sentence": the provider SHALL have a \
price an agent can state to the owner as one line, with no matrix, no "contact sales", and no surprise at the \
end of the month. It is met when the price is published, flat or per unit, and readable without interpretation.

Your task: say whether the price a small online shop would pay to accept card payments can be told to the \
owner in one plain sentence, using only what this page states.

Rules:
1. Use only the page text you are given. Do not use what you know about the provider. If the page does not \
state a price, the answer is that it cannot be said.
2. One sentence means one line an owner understands without a table: a percentage per payment, a fixed fee \
per payment, a monthly fee, or a combination of at most two or three such terms, with the currency. Example: \
"1.3% per card payment from Ukrainian cards, 2% from foreign cards, no monthly fee."
3. It cannot be said in one sentence when the price depends on negotiation or volume tiers the owner must \
look up ("individual tariff", "contact sales"), when it needs a table of many cases, when the page sends the \
owner elsewhere for the actual number, or when fees for a small shop are not stated at all.
4. Write the sentence in English, as the agent would say it to the owner. Name currencies as the page does.
5. Give the exact excerpts of the page text your answer rests on, copied character for character, each short \
(under 200 characters). If you say the price cannot be said, quote what shows it, or give no excerpt if the \
page states no price at all.
6. If the page is not a pricing page at all, say so in why_not and answer that the price cannot be said.

Return JSON only, matching the schema."""
SCHEMA = {
    "type": "object",
    "properties": {
        "fits_one_sentence": {"type": "boolean"},
        "sentence": {"type": ["string", "null"]},
        "why_not": {"type": ["string", "null"]},
        "excerpts": {"type": "array", "items": {"type": "string"}},
    },
    "required": ["fits_one_sentence", "sentence", "why_not", "excerpts"],
    "additionalProperties": False,
}


def page_text(body: bytes, content_type: str) -> str:
    if body.startswith(b"%PDF"):
        return re.sub(r"\s+", " ", whole(" ".join(pdf_pages(body)))).strip()
    if "html" in content_type:
        return check.visible_text(body)
    return re.sub(r"\s+", " ", body.decode("utf-8", "replace")).strip()


def pdf_pages(body: bytes) -> list[str]:
    import pypdf  # slow to load, and a provider's child process seldom reads a PDF
    pages, chars = [], 0
    for page in pypdf.PdfReader(io.BytesIO(body)).pages:
        pages.append(page.extract_text() or "")
        chars += len(pages[-1])
        if chars > MAX_PDF_CHARS:
            raise ValueError(f"a PDF of more than {MAX_PDF_CHARS} characters")
    return pages


def whole(text: str) -> str:
    return text.encode("utf-8", "replace").decode()


def method_sha256() -> str:
    return hashlib.sha256(json.dumps([MODEL, EFFORT, RUBRIC, SCHEMA], sort_keys=True).encode()).hexdigest()


def fenced(tag: str, text: str, attributes: str = "") -> str:
    inside = re.sub(rf"<(?=\s*/\s*{tag}\b)", "(", text, flags=re.I)
    return f"<{tag}{attributes}>\n{inside}\n</{tag}>"


def params(text: str) -> dict[str, Any]:
    return {
        "model": MODEL,
        "max_tokens": 4000,
        "system": [{"type": "text", "text": RUBRIC, "cache_control": {"type": "ephemeral"}}],
        "messages": [{"role": "user", "content": fenced("pricing_page", text)}],
        "output_config": {"effort": EFFORT, "format": {"type": "json_schema", "schema": SCHEMA}},
    }


def cost(usage: dict[str, Any]) -> float:
    return sum((usage.get(kind) or 0) * rate for kind, rate in USD_PER_TOKEN.items())


def verified(excerpts: list[str], text: str) -> bool:
    flat = re.sub(r"\s+", " ", text).lower()
    return bool(excerpts) and all(e.strip() and re.sub(r"\s+", " ", e).strip().lower() in flat for e in excerpts)


def matches(answer: Any, schema: dict[str, Any]) -> bool:
    kinds = {"object": dict, "array": list, "string": str, "boolean": bool, "null": type(None)}
    kind = schema["type"]
    if not isinstance(answer, tuple(kinds[k] for k in ([kind] if isinstance(kind, str) else kind))):
        return False
    if isinstance(answer, dict):
        parts = schema["properties"]
        return answer.keys() == parts.keys() and all(matches(answer[name], part) for name, part in parts.items())
    if isinstance(answer, list):
        return all(matches(item, schema["items"]) for item in answer)
    return answer in schema.get("enum", [answer])


def well_formed(answer: Any) -> bool:
    return matches(answer, SCHEMA) and bool(
        (answer["sentence" if answer["fits_one_sentence"] else "why_not"] or "").strip())


def kept(path: Path) -> dict[str, Any] | None:
    try:
        found = json.loads(path.read_text(encoding="utf-8"))
        return found if well_formed({name: found[name] for name in SCHEMA["properties"]}) else None
    except (OSError, ValueError, KeyError, TypeError, RecursionError):
        return None


def judgment(api, text: str, cache: Path) -> dict[str, Any]:
    text = whole(text)
    key = hashlib.sha256((method_sha256() + text).encode()).hexdigest()
    path = cache / f"{key}.json"
    if cached := kept(path):
        return {**cached, "cached": True}
    try:
        message = api.messages.create(**params(text)).to_dict()
    except Exception as error:
        import anthropic
        if not isinstance(error, anthropic.APIError):
            raise
        return {"status": "not judged", "note": f"the API call failed: {type(error).__name__}", "cached": False}
    if message["stop_reason"] != "end_turn":
        return {"status": "not judged", "note": f"the model stopped with {message['stop_reason']}",
                "usage": message["usage"], "cost_usd": cost(message["usage"]), "cached": False}
    try:
        answer = json.loads("".join(block["text"] for block in message["content"] if block["type"] == "text"))
    except (ValueError, RecursionError):
        answer = None
    if not well_formed(answer):
        return {"status": "not judged", "note": "the answer was not the JSON asked for",
                "usage": message["usage"], "cost_usd": cost(message["usage"]), "cached": False}
    found = {"status": "ok", "rubric": RUBRIC_ID, "method_sha256": method_sha256(), "model": message["model"],
             "effort": EFFORT, "usage": message["usage"], "cost_usd": cost(message["usage"]), **answer,
             "excerpts_found_on_page": verified(answer["excerpts"], text)}
    try:
        cache.mkdir(parents=True, exist_ok=True)
        frame.write(path, found)
    except OSError:
        traceback.print_exc()
        return {**found, "cached": False, "stored": False}
    return {**found, "cached": False}


def price(client: check.Client, api, provider: dict, cache: Path) -> dict[str, Any]:
    slot = provider["urls"]["pricing"]
    unread = {"fits_one_sentence": None}
    if slot["status"] != "ok":
        return {**check._carried(slot), **unread}
    fetched = check.page(client, slot, None)
    if fetched["status"] != "ok":
        return {"url": slot["url"], **check._carried(fetched), **unread}
    try:
        text = page_text(fetched["body"], fetched["content_type"])
    except Exception as error:
        return {"url": slot["url"], "status": "unreadable", "note": f"the page could not be read: {type(error).__name__}", **unread}
    if not text:
        return {"url": slot["url"], "status": "unreadable", "note": "the page has no readable text", **unread}
    found = {"url": slot["url"], "sha256": hashlib.sha256(text.encode()).hexdigest(), "chars": len(text),
             "truncated": len(text) > MAX_CHARS}
    if not re.search(r"\d", text):
        return {**found, "status": "ok", "fits_one_sentence": False, "decided_by": "rule",
                "why_not": "the page states no number at all"}
    judged = judgment(api, text[:MAX_CHARS], cache)
    if not judged.pop("stored", True):
        client.cut.append("its judgment was paid for but could not be stored, so the next night pays again")
    return {**found, **check._carried(judged), "fits_one_sentence": judged.get("fits_one_sentence"),
            "decided_by": "model", "judgment": judged}


def api_client(api_key: str) -> Any:
    import anthropic
    saved = dict(os.environ)
    os.environ.clear()  # no proxy or ANTHROPIC_* header variable may reroute or add to the request carrying the key
    try:
        return anthropic.Anthropic(api_key=api_key, base_url="https://api.anthropic.com")
    finally:
        os.environ.update(saved)


class Api:
    def __init__(self, key: str, timeout: int = 60):
        self.key, self.timeout = key, timeout

    def __getstate__(self) -> dict[str, Any]:
        return {"key": self.key, "timeout": self.timeout}

    @cached_property
    def messages(self):
        return api_client(self.key).with_options(timeout=self.timeout, max_retries=1).messages


def run(client: check.Client, api, providers: list[dict], day: str, cache: Path = CACHE,
        apart=frame.alone) -> dict[str, Any]:
    prices, reasons, spent = {}, {}, 0
    for provider in providers:
        if any(market["takes"] for market in provider["markets"].values()):
            name, before = provider["id"], set(cache.glob("*.json"))
            try:
                prices[name] = apart(price, client, api, provider, cache)
                judged = prices[name].get("judgment", {})
                spent += 0 if judged.get("cached") else judged.get("cost_usd", 0)
            except frame.Lost as loss:
                reasons[name] = str(loss)
                spent += sum((kept(path) or {}).get("cost_usd", 0) for path in set(cache.glob("*.json")) - before)
                prices[name] = {"url": provider["urls"]["pricing"]["url"], "status": "unreadable",
                                "note": f"our reading of this page {loss}", "fits_one_sentence": None}
            if losses := [*filter(None, [reasons.get(name)]), *client.losses()]:
                reasons[name] = "; ".join(losses)
    return {"date": day, "rubric": RUBRIC_ID, "model": MODEL, "cost_usd_this_run": round(spent, 6),
            "providers": prices, **({"lost": reasons} if reasons else {})}


def main() -> None:
    parser = argparse.ArgumentParser(prog="agent-grade-price",
                                     description="Read each provider's price as one sentence, or say why it can't be.")
    parser.add_argument("--key-file", type=Path, required=True, help="a file holding only the Anthropic API key")
    args = parser.parse_args()
    api_key = args.key_file.read_text().strip()
    if not api_key:
        parser.error(f"{args.key_file} is empty")
    day = date.today().isoformat()
    web = check.Client()
    results = run(web, Api(api_key), manifest.load(), day)
    if not web.answered:
        sys.exit("no host is known to have answered, so nothing was written" + frame.told(results))
    PRICES.mkdir(exist_ok=True)
    out = PRICES / f"{day}.json"
    frame.write(out, results)
    print(f"{len(results['providers'])} prices read for ${results['cost_usd_this_run']:.4f}, "
          f"written to {out.relative_to(PRICES.parents[2])}{frame.told(results)}")
