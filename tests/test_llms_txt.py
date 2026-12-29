import re
from pathlib import Path

from agent_grade import manifest

ROOT = Path(__file__).resolve().parents[1]
RAW = "https://raw.githubusercontent.com/agent-grade/agent-grade/main/"
TEXT = (ROOT / "llms.txt").read_text()


def test_every_provider_is_listed_under_each_of_its_countries():
    for code, country in manifest.COUNTRIES.items():
        section = TEXT.split(f"## Providers in {country}\n\n")[1].split("\n\n")[0]
        assert section.splitlines() == [
            f"- [{p['name']} {country}]({RAW}data/payments/providers/{p['id']}.json): "
            f"{'' if p['markets'][code]['takes'] else 'does not take businesses registered there. '}"
            f"{p['markets'][code]['why']}"
            for p in manifest.load() if code in p["markets"]]


def test_every_link_into_the_repository_is_a_file_here():
    paths = re.findall(re.escape(RAW) + r"([^)]+)", TEXT)
    assert paths and [path for path in paths if not (ROOT / path).is_file()] == []
