# 🧭 SWECC OSS Explorer

A **SWECC Labs** project: a polished, searchable browser for open issues across
the **~100 most active open-source projects on GitHub** — available as a
Python CLI and a web app.

Think "good first issue" aggregator, but with actual UX.

## Philosophy

**Nothing is stored, anywhere.** There is no database, no cache server, no
background crawler. Every search hits the [GitHub REST API](https://docs.github.com/en/rest/search)
live and shows you exactly what GitHub sees right now. The only thing ever saved
is an *optional* personal access token, and that lives in **your own browser's
localStorage** — never on a server.

| Surface | What it is | Where it lives |
|---|---|---|
| CLI | `swecc-oss` — search issues from your terminal | `src/swecc_oss_explorer/` |
| Website | filterable, shareable issue browser | `web/` (static, zero build step) |

The website is themed with the [SWECC design system](https://github.com/swecc-uw/swecc-ui):
its tokens and component styles are ported by hand into `web/styles.css` because
`@swecc/ui` is a React + StyleX library and this site intentionally has no build step.

## Quickstart (CLI)

Requires Python 3.10+.

```bash
git clone https://github.com/swecc-uw/swecc-oss-explorer
cd swecc-oss-explorer
pip install -e .
```

```bash
# Open issues across the top 100 most active repos on GitHub (default)
swecc-oss explore

# Only issues created in the last week; or 'any' to disable the age filter
swecc-oss explore --max-age 1w
swecc-oss explore --max-age any

# Python issues needing docs help in active projects, newest first
swecc-oss explore --label documentation --language python

# Free text search, JSON output for scripting
swecc-oss explore --scope all --query "pagination" --json
swecc-oss repos --scope top --json
```

GitHub allows **10 searches/minute** unauthenticated. Set `GITHUB_TOKEN` to raise
that to 30/minute — any token with no extra scopes works.

```bash
export GITHUB_TOKEN=ghp_yourtokenhere
```

## Website

The site is plain HTML/CSS/JS in [`web/`](web) — no build step, no framework,
no npm install. Open `web/index.html` in a browser or serve it:

```bash
python -m http.server 8000 --directory web
```

A **Max age** filter (default: past 2 months) keeps results fresh; it's
shareable in the URL via the `age` parameter (in days, or `age=` for any time).

It deploys automatically to GitHub Pages via
[`.github/workflows/deploy-pages.yml`](.github/workflows/deploy-pages.yml)
(enable **Settings → Pages → Source: GitHub Actions** once).

## How scope discovery works

Both surfaces build queries the same way — see [`src/swecc_oss_explorer/query.py`](src/swecc_oss_explorer/query.py):

- **`top` scope** — GitHub caps search queries at 256 characters, so OR-ing 100
  `repo:` qualifiers in one query isn't possible. Instead we (1) discover the
  top repos with a single search (`stars:>5000 pushed:>=last-30-days`,
  server-sorted by stars) and re-rank that pool client-side by activity score
  (see below), (2) greedily pack them into `repo:`-qualifier batches that each
  fit the 256-char budget, and (3) run one live search per batch, merging and
  re-sorting the results. The website streams batches in as they arrive, so
  results appear progressively.
- **`all` scope** — one global issue search, no repo filtering.

Both steps are live on every request.

### The "most active" heuristic

"Most active" is scored per repo as `0.70 * recency + 0.20 * open-issue buzz
+ 0.10 * stars`, implemented as `activity_score()` in
[`src/swecc_oss_explorer/discovery.py`](src/swecc_oss_explorer/discovery.py)
and mirrored as `activityScore()` in [`web/app.js`](web/app.js) — the two must
stay in sync. Recency decays exponentially from `pushed_at` (7-day half-life:
pushed today scores 1.0, pushed 30 days ago ~0.05); buzz and stars are
log-scaled `open_issues_count` and `stargazers_count`. Stars are a tiebreaker
only, because popularity barely moves week to week while push recency does.
All weights and reference counts are constants at the top of `discovery.py`,
so the heuristic stays swappable.

Why this shape — options considered, costed per page load:

| Option | Extra API calls per load | Verdict |
| ------ | ------------------------ | ------- |
| Commit-activity / participation stats (`/stats/participation`, 1 call per repo) | +100 core-API calls; unauthenticated core limit is 60/hr, and stats endpoints return 202 while GitHub computes, needing retries | Rejected: unaffordable without a token, and we have no backend |
| Recent issue/PR velocity via the search API (1 call per repo) | +100 search calls against a 10/min unauthenticated (30/min authenticated) search budget | Rejected: blows the search budget on one page load |
| Re-rank the single-search pool on fields the response already returns (`pushed_at`, `open_issues_count`, `stargazers_count`) | 0 — still 1 search call per load | **Chosen**: live, cheap, works unauthenticated, testable offline |

Known limitation: the candidate pool is still pre-filtered to `stars:>5000`,
so a very active repo under 5,000 stars won't appear. Lifting that floor
would need a second query (e.g. a `pushed:`-only search sorted by `updated`),
which trades pool quality for breadth — a separate decision.

## Project structure

```
src/swecc_oss_explorer/
├── cli.py         # typer commands: explore, repos, web, version
├── github.py      # minimal stateless GitHub REST client
├── discovery.py   # top-100-active heuristic
├── query.py       # query building (256-char budget, scoping rules)
└── explore.py     # chunked multi-repo search orchestration
web/
├── index.html     # single-page app shell
├── app.js         # live search, filters, URL sync, progressive batch search
└── styles.css     # @swecc/ui design tokens, ported to vanilla CSS
```

## Contributing

This repo is intentionally seeded with beginner-friendly issues so SWECC
members can make their first open-source contribution here. Start with
[issues labeled `good first issue`](https://github.com/swecc-uw/swecc-oss-explorer/issues?q=is%3Aissue+is%3Aopen+label%3A%22good+first+issue%22),
then read [CONTRIBUTING.md](CONTRIBUTING.md).

## License

[MIT](LICENSE)
