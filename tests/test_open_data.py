import json
from pathlib import Path

from sportscanner.agents.a2a.tools import compact_search_results
from sportscanner.crawlers.parsers.leisurecloud.sources import SOURCES
from sportscanner.open_data import credit

VENUES = json.loads((Path(__file__).parents[1] / "sportscanner" / "venues.json").read_text())


def test_every_open_feed_operator_is_credited():
    sites = {o["organisation_website"]: o["organisation"] for o in VENUES}
    for source in SOURCES:
        for slug in {s for venues in source.activities.values() for s in venues}:
            assert credit(sites[source.organisation_website], source.organisation_website, slug)
    bookteq = [(name, site) for site, name in sites.items() if site.endswith(".bookteq.com")]
    assert bookteq
    for name, site in bookteq:
        assert credit(name, site)["name"] == name


def test_credit_names_links_and_says_it_was_changed():
    got = credit("Be Well (Tower Hamlets)", "https://be-well.org.uk/")
    assert got["name"] == "Tower Hamlets Council"
    assert got["url"].startswith("https://") and "creativecommons.org" in got["licence_url"]
    assert got["changes"].startswith("Adapted")


def test_other_operators_have_no_credit():
    assert credit("Better", "https://www.better.org.uk") is None
    assert credit(None, None) is None
    assert credit("Gladstone Go", "https://www.gladstonego.cloud", "edinburghleisure-aplc") is None


def test_agents_are_given_the_source():
    source = credit("Everyone Active", "https://www.everyoneactive.com/")
    venues = compact_search_results([{"venue": "A", "source": source}, {"venue": "B"}])["venues"]
    assert venues[0]["source"] == {"name": source["name"], "url": source["url"]}
    assert "source" not in venues[1]
