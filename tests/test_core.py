"""Offline tests for Free Opportunity Scout core (mock HTTP, no network)."""
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from core import (
    clean_prize,
    parse_deadline,
    parse_query,
    rank_opportunities,
    scout,
)

NOW = datetime(2026, 12, 14, 2, 0, tzinfo=timezone.utc)

DEVPOST_AI = {
    "hackathons": [
        {
            "title": "Zyrelyx Global AI Hackathon",
            "url": "https://zyrelyx.devpost.com/",
            "open_state": "open",
            "displayed_location": {"location": "Online"},
            "submission_period_dates": "Dec 01 - 31, 2026",
            "time_left_to_submission": "18 days left",
            "prize_amount": "$<span data-currency-value>15,000</span>",
            "themes": [{"name": "Machine Learning/AI"}],
            "registrations_count": 1200,
            "invite_only": False,
            "organization_name": "Zyrelyx",
        },
        {
            "title": "Expired AI Jam",
            "url": "https://expired.devpost.com/",
            "open_state": "open",
            "displayed_location": {"location": "Online"},
            "submission_period_dates": "Nov 01 - 10, 2026",
            "time_left_to_submission": "ended",
            "prize_amount": "$<span data-currency-value>99,000</span>",
            "themes": [{"name": "Machine Learning/AI"}],
            "registrations_count": 10,
            "invite_only": False,
        },
        {
            "title": "Invite Only AI Secret",
            "url": "https://secret.devpost.com/",
            "open_state": "open",
            "displayed_location": {"location": "Online"},
            "submission_period_dates": "Dec 01 - 31, 2026",
            "prize_amount": "$<span data-currency-value>50,000</span>",
            "themes": [{"name": "Machine Learning/AI"}],
            "invite_only": True,
        },
        {
            "title": "Tiny Cooking Jam",
            "url": "https://cooking.devpost.com/",
            "open_state": "open",
            "displayed_location": {"location": "Online"},
            "submission_period_dates": "Dec 01 - 20, 2026",
            "time_left_to_submission": "6 days left",
            "prize_amount": "$<span data-currency-value>0</span>",
            "themes": [{"name": "Food"}],
            "registrations_count": 5,
            "invite_only": False,
        },
    ]
}

HN = {
    "hits": [
        {
            "title": "Show HN: Free AI hackathon list",
            "url": "https://example.org/ai-hack",
            "created_at": "2026-12-10T00:00:00Z",
            "points": 42,
            "objectID": "1",
        }
    ]
}


def make_opener(devpost=None, hn=None, fail=False):
    def opener(url, timeout):
        if fail:
            raise OSError("network down (mock)")
        if "devpost.com" in url:
            return json.dumps(devpost if devpost is not None else DEVPOST_AI).encode()
        if "hn.algolia.com" in url:
            return json.dumps(hn if hn is not None else HN).encode()
        raise AssertionError(f"unexpected url {url}")

    return opener


def test_clean_prize_strips_html():
    assert clean_prize("$<span data-currency-value>15,000</span>") == ("$15,000", 15000.0)
    assert clean_prize(None) == ("not listed", 0.0)


def test_parse_deadline_formats():
    assert parse_deadline("Dec 01 - 31, 2026").isoformat() == "2026-12-31"
    assert parse_deadline("Nov 19 - Dec 14, 2026").isoformat() == "2026-12-14"
    assert parse_deadline("garbage") is None
    assert parse_deadline(None) is None


def test_parse_query_categories():
    assert parse_query("find me a free AI hackathon online")["category"] == "ai"
    assert parse_query("web3 bounty gratis")["category"] == "web3"
    assert parse_query("game jam with prizes")["category"] == "game"
    assert parse_query("any free mint today?")["category"] == "mint"
    assert parse_query("hello there")["category"] == "general"


def test_rank_filters_expired_and_invite_only():
    ranked = rank_opportunities(DEVPOST_AI["hackathons"], parse_query("ai hackathon"), NOW)
    titles = [o["title"] for o in ranked]
    assert "Expired AI Jam" not in titles
    assert "Invite Only AI Secret" not in titles
    assert titles[0] == "Zyrelyx Global AI Hackathon"


def test_scout_success_card_has_real_fields_and_source():
    out = scout("free AI hackathon online", opener=make_opener(), now=NOW)
    assert "Zyrelyx Global AI Hackathon" in out
    assert "$15,000" in out
    assert "2026-12-31" in out
    assert "https://zyrelyx.devpost.com/" in out
    assert "Devpost" in out
    assert "Alternative" in out  # second card / fallback option present


def test_scout_query_change_changes_ranking():
    # Cooking query should surface the cooking jam first, not the AI one.
    out = scout("cooking food hackathon", opener=make_opener(), now=NOW)
    assert out.index("Tiny Cooking Jam") < out.index("Zyrelyx")


def test_scout_api_failure_is_honest_no_invented_data():
    out = scout("free AI hackathon", opener=make_opener(fail=True), now=NOW)
    assert "could not reach" in out.lower() or "unavailable" in out.lower()
    assert "Zyrelyx" not in out
    assert "devpost.com/hackathons" in out  # manual fallback link


def test_scout_empty_devpost_falls_back_to_hn():
    out = scout("free AI hackathon", opener=make_opener(devpost={"hackathons": []}), now=NOW)
    assert "Show HN: Free AI hackathon list" in out
    assert "Hacker News" in out
    assert "unverified" in out.lower()


def test_scout_mint_query_warns_unverified():
    out = scout("any free mint?", opener=make_opener(devpost={"hackathons": []}), now=NOW)
    assert "mint" in out.lower()
    assert "verify" in out.lower()


if __name__ == "__main__":
    import traceback

    tests = [(n, f) for n, f in sorted(globals().items()) if n.startswith("test_")]
    failed = 0
    for name, fn in tests:
        try:
            fn()
            print(f"PASS {name}")
        except Exception:
            failed += 1
            print(f"FAIL {name}")
            traceback.print_exc()
    print(f"{len(tests) - failed}/{len(tests)} passed")
    raise SystemExit(1 if failed else 0)
