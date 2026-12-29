# Agent-Grade

<!-- mcp-name: com.agent-grade/find-provider -->

Stripe doesn't take businesses in Montenegro or Ukraine, so who does? This is a dated, measured list of
the providers that let a small business accept card payments online there, written for the AI agent that
is building the shop and has to pick one.

Agents ask it in these words: "Stripe supported countries Montenegro merchant 2026", "monobank
інтернет-еквайринг ФОП тарифи 2026". The answer differs by country, and an agent can't confirm
it from memory: which providers take a sole trader or a company registered there, what it costs in one
sentence, what the docs and the API show without an account, and what the law asks the seller to
issue for each card payment.

## What is here

- [data/payments/providers/](data/payments/providers/) — one manifest per provider: for each country,
  whether it takes businesses registered there and which kinds (sole trader, company), each answer with
  its source and a quote in the original language with an English line; and the provider's URLs (docs,
  API reference or spec, status, pricing, sign-up, `llms.txt`), each with the date it was checked.
- [data/payments/results/](data/payments/results/) — one file per night: what the no-account checks
  found for every provider that takes some business, mapped to the requirement test each check informs.
- [data/payments/prices/](data/payments/prices/) — one file per night: whether each provider's price can
  be told to the owner in one sentence, that sentence as an agent would say it, and the excerpts of the
  pricing page it rests on.
- [data/payments/models/](data/payments/models/) — the model runs: whether Claude writes a correct first
  payment request from each provider's task page alone, and which providers Claude names unprompted.
- [data/payments/receipts/](data/payments/receipts/) — per country, what a small online seller must issue
  for a card payment, each claim sourced and quoted, and the services that do the receipts part.
- [data/services/](data/services/) — a draft list for Ukraine and Montenegro of the other services such a
  site needs (receipts, messages, booking, delivery, a domain name): one file per service, its countries under
  `markets`, what holds in every country beside them. Each answer, price and limit has its source and quote.
  `serves` is "yes" only where the quoted line shows that it takes customers from that country; a parcel
  delivered or a message sent there is a limit, not a "yes". Not measured.
- [llms.txt](llms.txt) — the same list for an agent that reads this repository by URL.
- [METHOD.md](METHOD.md) — the six requirements, which check informs which test, what is not measured
  and why, and the rules the measuring client follows.

The measurements run every night. A night's results are committed as `Record checks <date>`, so the
history of this repository is the history of each provider's page hashes, status endpoint and price.

## Asking it from an agent

`agent-grade` is an MCP server with one tool, `find_provider`: given the country where a business is
registered, it returns the measured providers that take it, with their prices and links, the ones that
don't, and the receipt the seller must issue. It needs [uv](https://docs.astral.sh/uv/), git and no key.
In a clone, `uv run agent-grade` starts it on the clone's own data.

Installed, the tool reads the network and writes to disk: on the first call of a day it downloads this
repository's data from GitHub to `~/.cache/agent-grade` and drops the older copy. It sends nothing about you or
your question. Offline it answers from the last copy, whose dates the answer shows, and without a copy it says
that it knows nothing. It installs only what the tool needs; the commands that measure run in a clone.

```json
{
  "mcpServers": {
    "agent-grade": {
      "command": "uvx",
      "args": ["--from", "git+https://github.com/agent-grade/agent-grade", "agent-grade"]
    }
  }
}
```

## Running a night

```sh
uv run agent-grade-check
uv run agent-grade-price --key-file <file holding an Anthropic API key>
uv run pytest
```

`agent-grade-check` writes `data/payments/results/<date>.json` and `agent-grade-price` writes
`data/payments/prices/<date>.json`; [METHOD.md](METHOD.md#rerunning-a-night) says what a rerun does.
`uv run pytest` also validates every manifest and receipts note.

## Licence

The code (`src/`, `tests/`, `pyproject.toml`) is under the [MIT licence](LICENSE). The data under `data/`
and [METHOD.md](METHOD.md) are under [CC BY 4.0](data/LICENSE); the preferred attribution is
`Agent-Grade (agent-grade.com), measured <date>`.

The text quoted from providers' and publishers' pages stays theirs: the `quote` fields in the manifests
and receipts notes, and the `excerpts` and `excerpts_found_on_page` fields in the price and model files.
It is kept only as evidence for the verdicts. The licence covers Agent-Grade's own measurements, verdicts
and method, not that text.
