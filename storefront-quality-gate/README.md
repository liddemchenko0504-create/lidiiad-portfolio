# Storefront Quality Gate

Nightly SEO and merchandising checks for ilmakiage.com. It crawls a fixed list of public pages
across the US, UK, DE and AU stores, checks each one against rules R01–R17, stores the results in
SQLite, writes a dashboard and posts **new** failures to Slack. A new High-severity failure makes
the run exit with code 1, so it can block a release.

The design and rules come from the prototype in `reference/gate.html` (a static snapshot of 3 Dec 2026).

![Dashboard after two live runs on 3 Dec 2026](docs/dashboard.png)

> This project lives in the `storefront-quality-gate/` folder of the portfolio repository. Run all
> commands below from that folder (`cd storefront-quality-gate`). The nightly workflow is at
> `.github/workflows/storefront-quality-gate.yml` in the repository root, because GitHub only reads
> workflows from there.

## Crawl rules

- **Read-only.** Only GET requests leave the browser. Every other method (form posts,
  add-to-cart calls, analytics beacons) is stopped in the browser and never reaches a server;
  the run log counts them. Nothing is clicked, typed or submitted, and the browser starts with
  no cookies and no login.
- **robots.txt** of the storefront is honoured for pages, same-host subresources and sitemaps.
  If robots.txt can't be read (5xx or network error), nothing is crawled.
- **One page fetch every 2 seconds** (page navigations and the robots.txt/sitemap GETs).
  `--interval` can raise this, never lower it. Images, fonts and media are not downloaded.
  The `<img>` tags stay in the page, so the alt-text check still works.
- User agent: `IL-MAKIAGE-QualityGate/1.0`.

## Setup

```bash
python3.12 -m venv .venv
```

```bash
source .venv/bin/activate
```

```bash
pip install -r requirements.txt
```

```bash
python -m playwright install chromium
```

```bash
cp .env.example .env
```

Then fill in `.env`:

| Variable | What it is |
|---|---|
| `SLACK_WEBHOOK_URL` | Slack incoming webhook. Empty = print the message instead of posting. |
| `SITE_BASE_URL` | Storefront root for robots.txt and sitemaps (default `https://www.ilmakiage.com`). |
| `DASHBOARD_URL` | Optional link to the published dashboard, added to the Slack message. |
| `CHROMIUM_PATH` | Optional: use an existing Chromium binary instead of Playwright's. |

## Run locally

```bash
python -m gate run
```

This crawls the pages (about 2–3 minutes for 17 pages), stores the run in `data/gate.sqlite`,
writes `dashboard/results.json`, posts to Slack if a webhook is set, and exits with:

| Exit code | Meaning |
|---|---|
| 0 | No new High-severity failure |
| 1 | At least one **new** High-severity failure since the previous stored run |
| 2 | Config error, or no page could be loaded (nothing stored) |

Useful options:

```bash
python -m gate run --dry-run
```

`--dry-run` crawls and checks against the last stored run, then prints the Slack message.
It doesn't write the database, post to Slack or touch `dashboard/results.json` (add
`--out file.json` to keep the results). Its exit code is the same as a real run's.

```bash
python -m gate run --only cat-uk,pdp-classic-de
```

`--only` checks a few pages; it always behaves as a dry run so partial runs don't distort history.

```bash
python -m gate validate
```

```bash
python -m gate run --only pdp-classic-de --save-html tests/fixtures/live
```

`--save-html` saves each page's rendered HTML. Saved pages can become new test fixtures.

`validate` checks `config/urls.yaml` and `config/rules.yaml` without crawling.

### View the dashboard

The dashboard is one static page that reads `results.json`. Browsers don't let a page opened as
a file read other files, so serve the folder:

```bash
python -m http.server -d dashboard 8000
```

Then open http://localhost:8000. It shows the headline figures, the last-run time and duration,
the page × rule heatmap (filter by market, page type or "only new"), rules sorted by severity
with a 30-run history, sitewide checks, page and rule detail with evidence and the date each
failure was first seen, and this run's Slack message.

### Run a check now (from the dashboard)

The dashboard has a **Run check now** button. It opens the workflow on GitHub; press
**Run workflow** there (you need to be signed in with write access to the repository). The run
takes about 3–5 minutes, including the GitHub Pages update. Leave the dashboard open: after the
button is pressed it checks for new results every 20 seconds (otherwise every minute) and
redraws by itself when a newer run lands, keeping your filters and the selected cell.

The page itself never runs checks and holds no token, so nobody else can start a crawl from it.
The button's link comes from `run_workflow_url` in `results.json` (filled in by GitHub Actions),
or from the `gate-run-url` meta tag in `dashboard/index.html`.

### Tests

```bash
python -m pytest
```

Every rule has pass/fail (and warn/n-a where it applies) tests. They load the HTML fixtures in
`tests/fixtures/` into Chromium through the same extraction code the crawl uses, with no network.
There are also tests for first_seen / "new since last run", the Slack message, exit codes,
`--dry-run`, the GET-only guard, robots.txt and the rate limit.

## Add a URL

Add a line to `config/urls.yaml`:

```yaml
  - {id: cat-lips-uk, url: "https://www.ilmakiage.com/uk/lips", type: category, market: UK, label: Lips UK, group: cat-lips}
```

- `id` is the key in the database. Keep it stable, because renaming it starts a new history.
- `type` is one of `home | category | pdp | quiz | guide | info`. `market` is one of `US | UK | DE | AU`.
- `label` is the dashboard column name. `group` ties the same product or template across markets;
  R06, R08 and R14 use it to compare markets.

A new page's failures count as new on its first night, so expect one Slack message for it.

## Add a rule

1. Add an entry to `config/rules.yaml`:

   ```yaml
     - id: R18
       name: Product title under 60 characters
       severity: Low
       owner: Content
       description: Titles longer than 60 characters get cut off in search results.
       applies_to: {types: [pdp]}     # or {markets: [DE]}, {} for all pages, or "site"
       check: title_length
       params: {max: 60}
   ```

2. Add one function to `gate/checks/page.py` (or `site.py` for `applies_to: site`):

   ```python
   @check("title_length")
   def title_length(page: PageData, params: dict, ctx: Context) -> Result:
       n = len(page.title or "")
       ev = f"title is {n} characters"
       return PASS(ev) if n <= params.get("max", 60) else FAIL(ev)
   ```

That's it: the engine, storage, dashboard and Slack pick the rule up from the YAML. A page check
gets the page's `PageData` (see `gate/models.py` for every extracted field) and a `Context` with
all pages and the sitewide data. A site check gets `(params, ctx)`. Pages outside `applies_to`,
or pages that failed to load, get `na` automatically. `python -m gate validate` reports a rule
whose `check` isn't registered.

If the rule needs a field that isn't extracted yet, add it to `PageData` and to `EXTRACT_JS` in
`gate/extract.py`.

## How "new" and first_seen work

- `results.first_seen` is the start of the current unbroken run of the same status for that page
  and rule. A failure that has been failing since 1 Dec keeps `first_seen = 1 Dec`.
- A result is **new** when it is `fail` now and wasn't `fail` in the previous stored run
  (including pages new to the list).
- The very first run is a baseline: nothing counts as new and Slack gets a one-line summary.
- Sitewide rules (R14–R17) are stored with `page_id = "_site"`.

## Database

`data/gate.sqlite` has these tables:

| Table | Contents |
|---|---|
| `runs` | id, started_at, finished_at, duration_s, pages_checked, rules_checked, base_url, navigations, blocked_requests, exit_code, git_sha |
| `pages` | run_id, page_id, url, final_url, status_code, type, market, error, data_json (everything extracted) |
| `results` | run_id, page_id, rule_id, status (pass/warn/fail/na), evidence, first_seen |
| `site` | run_id, data_json (robots.txt and sitemap facts) |

## GitHub Actions

`.github/workflows/storefront-quality-gate.yml` (in the repository root) runs every night at 02:17 UTC, and can also be started by hand or
called from another workflow. It installs everything, runs the tests, runs the gate, commits
`data/gate.sqlite` and `dashboard/results.json` back to the repository so history carries over,
and then fails the job if the gate exited with 1 or 2. A release workflow can call it with
`uses: ./.github/workflows/storefront-quality-gate.yml` and stop when it fails.

Set these in the repository settings:

| Setting | Kind |
|---|---|
| `SLACK_WEBHOOK_URL` | secret |
| `SITE_BASE_URL` | variable, optional |
| `DASHBOARD_URL` | variable, optional |

To publish the dashboard, serve the `dashboard/` folder with GitHub Pages or any static host.

## Layout

```
config/urls.yaml, rules.yaml   pages and rules
gate/fetcher.py                robots.txt, rate limit, GET-only Playwright crawl, sitemaps
gate/extract.py                in-page extraction + extruct JSON-LD -> PageData
gate/checks/                   @check registry, page rules R01-R13, site rules R14-R17
gate/engine.py                 applies rules to pages
gate/store.py                  SQLite, first_seen, new since last run, history
gate/slack.py, report.py       Slack message, dashboard/results.json
gate/cli.py                    python -m gate run | validate
dashboard/index.html           the dashboard
tests/                         pytest + HTML fixtures
reference/gate.html            the prototype this reproduces
```
