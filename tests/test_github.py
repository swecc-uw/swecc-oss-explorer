"""Tests for the GitHub client and discovery — network calls are mocked."""

from datetime import datetime, timezone

import pytest

from swecc_oss_explorer.discovery import (
    activity_score,
    discover,
    repo_full_names,
    top_active_repos,
)
from swecc_oss_explorer.github import GitHubClient, GitHubError, RateLimitError


class FakeResponse:
    def __init__(self, status_code=200, payload=None, text=""):
        self.status_code = status_code
        self._payload = payload if payload is not None else {}
        self.text = text or str(self._payload)

    def json(self):
        return self._payload


class FakeSession:
    """Records requests; returns canned responses keyed by path."""

    def __init__(self, responses):
        self.responses = responses  # list of (path_prefix, FakeResponse)
        self.calls = []
        self.headers = {}

    def get(self, url, params=None, timeout=None):
        self.calls.append((url, params))
        for i, (prefix, resp) in enumerate(self.responses):
            if prefix in url:
                self.responses.pop(i)  # responses are consumed in order
                return resp
        return FakeResponse(200, {})


def make_client(responses):
    client = GitHubClient(token="test-token")
    fake = FakeSession(responses)
    fake.headers = client.session.headers  # carry over headers set in __init__
    client.session = fake
    return client


# ---------- GitHubClient ----------

def test_search_issues_returns_items():
    payload = {"items": [{"id": 1}], "total_count": 1}
    client = make_client([("/search/issues", FakeResponse(200, payload))])
    assert client.search_issues("is:issue") == [{"id": 1}]


def test_rate_limit_raises_specific_error():
    client = make_client([("/search", FakeResponse(403, {}, text="API rate limit exceeded"))])
    with pytest.raises(RateLimitError):
        client.search_issues("is:issue")


def test_422_raises_github_error():
    client = make_client([("/search", FakeResponse(422, {"message": "query is too long"}))])
    with pytest.raises(GitHubError):
        client.search_issues("x" * 300)


def test_token_from_argument_sets_auth_header():
    client = make_client([])
    assert client.session.headers["Authorization"] == "Bearer test-token"


# ---------- discovery ----------

def test_top_active_repos_uses_pushed_recently_query():
    payload = {"items": [], "total_count": 0}
    client = make_client([("/search/repositories", FakeResponse(200, payload))])
    top_active_repos(client, limit=10)
    url, params = client.session.calls[0]
    assert "pushed:>=" in params["q"] and "stars:>5000" in params["q"]
    assert params["sort"] == "stars" and params["per_page"] == 10


def test_discover_all_returns_empty():
    client = make_client([])
    assert discover(client, "all") == []


def test_repo_full_names():
    assert repo_full_names([{"full_name": "a/b"}, {"full_name": ""}]) == {"a/b"}


# ---------- activity_score ----------

NOW = datetime(2026, 12, 1, 12, 0, 0, tzinfo=timezone.utc)


def _repo(pushed_at, stars=5_001, open_issues=10):
    return {
        "full_name": "o/r",
        "pushed_at": pushed_at,
        "stargazers_count": stars,
        "open_issues_count": open_issues,
    }


def test_activity_score_prefers_recent_push_over_stars():
    # A repo pushed today with barely 5k stars must outrank a 200k-star repo
    # that hasn't pushed in 30 days: recency carries the score, stars don't.
    fresh = _repo("2026-12-01T11:00:00Z", stars=5_001, open_issues=10)
    stale = _repo("2026-11-01T11:00:00Z", stars=200_000, open_issues=500)
    assert activity_score(fresh, NOW) > activity_score(stale, NOW)


def test_activity_score_stars_break_ties():
    # Same push time, same open-issue count: more stars wins, narrowly.
    low = _repo("2026-12-01T11:00:00Z", stars=5_001, open_issues=50)
    high = _repo("2026-12-01T11:00:00Z", stars=90_000, open_issues=50)
    assert activity_score(high, NOW) > activity_score(low, NOW)


def test_activity_score_open_issues_break_ties():
    # Same push time, same stars: a livelier issue tracker wins.
    quiet = _repo("2026-12-01T11:00:00Z", stars=10_000, open_issues=0)
    busy = _repo("2026-12-01T11:00:00Z", stars=10_000, open_issues=800)
    assert activity_score(busy, NOW) > activity_score(quiet, NOW)


def test_activity_score_missing_pushed_at_sorts_last_not_crash():
    missing = {"full_name": "o/r", "stargazers_count": 200_000, "open_issues_count": 500}
    pushed = _repo("2026-12-01T11:00:00Z", stars=5_001, open_issues=10)
    assert activity_score(missing, NOW) < activity_score(pushed, NOW)
    assert activity_score({"full_name": "o/r", "pushed_at": "not-a-date"}, NOW) == 0.0


def test_activity_score_bounded_zero_to_one():
    extreme = _repo("2026-12-01T11:59:00Z", stars=10_000_000, open_issues=100_000)
    assert 0.0 <= activity_score(extreme, NOW) <= 1.0
    assert 0.0 <= activity_score({}, NOW) <= 1.0


def test_top_active_repos_ranks_by_activity_not_stars():
    # Search API returns the pool stars-sorted; the function must re-rank it
    # by activity, still in a single search call with the same query shape.
    stale_star = _repo("2026-11-01T11:00:00Z", stars=200_000, open_issues=500)
    stale_star["full_name"] = "stale/huge"
    fresh_small = _repo("2026-12-01T11:00:00Z", stars=5_001, open_issues=10)
    fresh_small["full_name"] = "fresh/small"
    payload = {"items": [stale_star, fresh_small], "total_count": 2}
    client = make_client([("/search/repositories", FakeResponse(200, payload))])
    ranked = top_active_repos(client, limit=10)
    assert [r["full_name"] for r in ranked] == ["fresh/small", "stale/huge"]
    assert len(client.session.calls) == 1
    _, params = client.session.calls[0]
    assert "pushed:>=" in params["q"] and "stars:>5000" in params["q"]
