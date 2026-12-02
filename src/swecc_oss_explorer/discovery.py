"""Repo discovery: which repos should the explorer scan?

Everything is resolved live on every run (nothing is cached to disk):

* ``top`` — the top N most active open-source repos, ranked by an activity
  score computed from fields the repo-search response already returns
  (``pushed_at``, ``open_issues_count``, ``stargazers_count``). See
  :func:`activity_score` and the "How scope discovery works" section of the
  README for the rationale and the API-cost comparison that led here.
"""

from __future__ import annotations

import math
from datetime import datetime, timedelta, timezone

from .github import GitHubClient

# Heuristic knobs for "most active". Tuned to keep it to ONE search call.
TOP_REPO_MIN_STARS = 5_000
TOP_REPO_PUSHED_WITHIN_DAYS = 30

# Activity-score weights for :func:`activity_score`. Stars are deliberately a
# small tiebreaker only: popularity barely moves week to week, while push
# recency does, so recency carries the score. Keep the weights summing to 1.
ACTIVITY_WEIGHT_RECENCY = 0.70
ACTIVITY_WEIGHT_OPEN_ISSUES = 0.20
ACTIVITY_WEIGHT_STARS = 0.10
# Half-life (days) of the recency term: a repo pushed 7 days ago scores half
# as much on recency as one pushed today; one pushed 30 days ago ~0.05.
ACTIVITY_PUSH_HALF_LIFE_DAYS = 7
# Reference counts that saturate the log-scaled terms at 1.0. A repo with
# 1,000 open issues scores full marks on buzz; one with 100,000 stars scores
# full marks on popularity. These are scale anchors, not cutoffs.
ACTIVITY_OPEN_ISSUES_REFERENCE = 1_000
ACTIVITY_STARS_REFERENCE = 100_000

SCOPES = ("top", "all")


def _log_scaled(value: int, reference: int) -> float:
    """``log10(1 + value)`` scaled so ``value == reference`` maps to 1.0.

    Capped at 1.0: beyond the reference a repo is already "maximally buzzy"
    (or popular) and extra counts should not dominate the score.
    """
    return min(1.0, math.log10(1 + max(0, value)) / math.log10(1 + reference))


def activity_score(repo: dict, now: datetime | None = None) -> float:
    """Activity score in [0, 1] for one repo-search result dict.

    ``0.70 * recency + 0.20 * open-issue buzz + 0.10 * stars`` where:

    * recency decays exponentially from ``pushed_at`` (half-life
      :data:`ACTIVITY_PUSH_HALF_LIFE_DAYS`) — a repo pushed today scores 1.0,
      one pushed 30 days ago ~0.05;
    * buzz is log-scaled ``open_issues_count`` — open issues proxy for a live
      community filing and triaging work, not just drive-by stars;
    * stars are a log-scaled tiebreaker only.

    Uses only fields the search API already returns, so scoring costs zero
    extra API calls. Missing/invalid ``pushed_at`` scores 0 on recency
    (the repo sorts last instead of crashing the run); missing counts
    score 0 on their term.
    """
    now = now or datetime.now(timezone.utc)
    try:
        pushed = datetime.fromisoformat(str(repo.get("pushed_at", "")).replace("Z", "+00:00"))
        if pushed.tzinfo is None:
            pushed = pushed.replace(tzinfo=timezone.utc)
        age_days = max(0.0, (now - pushed).total_seconds() / 86400)
        recency = 0.5 ** (age_days / ACTIVITY_PUSH_HALF_LIFE_DAYS)
    except (ValueError, TypeError):
        recency = 0.0
    buzz = _log_scaled(int(repo.get("open_issues_count") or 0), ACTIVITY_OPEN_ISSUES_REFERENCE)
    popularity = _log_scaled(int(repo.get("stargazers_count") or 0), ACTIVITY_STARS_REFERENCE)
    return (
        ACTIVITY_WEIGHT_RECENCY * recency
        + ACTIVITY_WEIGHT_OPEN_ISSUES * buzz
        + ACTIVITY_WEIGHT_STARS * popularity
    )


def top_active_repos(client: GitHubClient, limit: int = 100) -> list[dict]:
    """Top `limit` repos by activity score among repos pushed in the last 30 days.

    Still a single search call: the query fetches the popular-and-recent
    candidate pool (``stars:>5000 pushed:>=last-30-days``, server-sorted by
    stars) and the pool is re-ranked client-side by :func:`activity_score`.
    Stars therefore pre-filter the pool but no longer decide the order, so
    the list actually moves week to week as repos push. The candidate pool
    is stars-prefiltered by design — a very active repo under 5,000 stars
    still won't appear; lifting that floor would need a second query and is
    a separate trade-off (see README).
    """
    since = (datetime.now(timezone.utc) - timedelta(days=TOP_REPO_PUSHED_WITHIN_DAYS)).strftime(
        "%Y-%m-%d"
    )
    query = f"stars:>{TOP_REPO_MIN_STARS} pushed:>={since} archived:false"
    repos = client.search_repos(query, sort="stars", per_page=min(limit, 100))
    ranked = sorted(repos, key=activity_score, reverse=True)
    return ranked[:limit]


def discover(client: GitHubClient, scope: str, limit: int = 100) -> list[dict]:
    """Return the repo set for a scope. ``all`` returns [] (no repo filter)."""
    if scope == "top":
        return top_active_repos(client, limit=limit)
    return []


def repo_full_names(repos: list[dict]) -> set[str]:
    """``{'owner/name', ...}`` used for client-side filtering of search results."""
    return {r.get("full_name", "") for r in repos if r.get("full_name")}
