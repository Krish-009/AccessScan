# AccessScan

[![CI](../../actions/workflows/ci.yml/badge.svg)](../../actions/workflows/ci.yml)

AccessScan checks a public web page for accessibility problems. Give it a URL and it downloads
the page, checks the HTML against 12 rules, most of them from
[WCAG 2.2](https://www.w3.org/TR/WCAG22/), and gives it a score from 0 to 100.

- **Every issue is actionable.** It comes with a severity, the HTML that caused it, the WCAG
  criterion, and a fix in plain language.
- **Reports are saved.** Each one has a link you can share.
- **Sites have a history.** A chart and a table show how a site's score changes over time.

The back end is Python (FastAPI, PostgreSQL). The front end is TypeScript (Next.js, Tailwind CSS).

**Contents:** [What it checks](#what-it-checks) · [How it works](#how-it-works) ·
[Run it locally](#run-it-locally) · [Security](#security) · [Measurements](#measurements) ·
[Known limitations](#known-limitations) · [Deploy it](#deploy-it)

## What it checks

| Check | WCAG | Severity |
| --- | --- | --- |
| Images and image buttons have a text alternative | 1.1.1 | Critical |
| Links have a name | 2.4.4 | Critical |
| Links say where they go, not "click here" | 2.4.4 | Moderate |
| Form fields have a label (a placeholder is not one) | 1.3.1, 4.1.2 | Serious |
| Buttons have an accessible name | 4.1.2 | Critical |
| The page declares its language | 3.1.1 | Serious |
| The page has a title | 2.4.2 | Serious |
| Headings don't skip levels | 1.3.1 | Moderate |
| The page has exactly one top-level heading | Best practice | Minor |
| Frames have a title | 4.1.2 | Serious |
| The viewport lets people zoom | 1.4.4 | Serious |
| Videos have a captions track | 1.2.2 | Serious |
| Data tables have header cells | 1.3.1 | Moderate |

The two link checks are one rule, which is why 12 rules make 13 rows.

**The score.** Each rule that finds something adds a penalty: its weight (critical 10, serious 5,
moderate 2, minor 1) times `1 + log2(number of findings)`. The score is
`100 × e^(−total penalty / 50)`, and never below 1. So one critical issue scores 82. The
logarithm is there because one broken component repeated 100 times on a page is one thing to
fix, not 100.

**A score of 100 does not mean a page is accessible.** It means none of these 12 rules found a
problem. See [Known limitations](#known-limitations).

## How it works

```mermaid
flowchart LR
    B[Browser] -->|pages| F["Front end<br/>Next.js on Vercel"]
    B -->|scans and reports| A["API<br/>FastAPI on Cloud Run"]
    A -->|saves reports| D[("PostgreSQL<br/>on Neon")]
    A -->|downloads the page| S["The site<br/>being scanned"]
```

The browser calls the API directly. A scan goes through these steps:

1. **Rate limit:** 10 scans per visitor per minute.
2. **Cache:** a URL scanned in the last 10 minutes returns that report again.
3. **Fetch:** the safe fetcher refuses anything that isn't a public web page
   ([Security](#security)).
4. **Check:** the page is parsed once, and every rule runs on the same tree.
5. **Save:** the score and issues go into PostgreSQL, and the report's ID becomes its link.

| Path | What's there |
| --- | --- |
| `backend/src/accessscan/` | The API: `main.py` (routes), `fetcher.py`, `scanner.py`, `scoring.py`, `privacy.py`, `rules/` |
| `backend/migrations/` | Database schema (Alembic) |
| `backend/scripts/` | The latency benchmark and the comparison with axe-core |
| `frontend/src/app/` | Pages: home, report, site history |
| `frontend/src/lib/` | API client, response parsing, Content-Security-Policy |

Labels such as `(D36)` in code comments refer to the project's private design log.

### API

| Request | Returns |
| --- | --- |
| `POST /scans` with `{"url": "https://example.com"}` | A new report, or the cached one |
| `GET /scans/{id}` | A saved report |
| `GET /sites/{host}/history?limit=50` | A site's scans, newest first |
| `GET /health` | `{"status": "ok"}` and the version |

The API documents itself at `/docs`. The `X-Cache` response header on `POST /scans` is `HIT` or
`MISS`.

## Run it locally

You need [Docker](https://docs.docker.com/get-docker/) and [Node.js 24](https://nodejs.org/) or
newer. These commands work in PowerShell, macOS and Linux.

**1. Start the API and the database.** Copy the settings file, then open `.env` and change
`POSTGRES_PASSWORD`:

```
cp .env.example .env
docker compose up --build
```

The API is ready when <http://localhost:8000/health> answers.

**2. Start the front end** in a second terminal:

```
cd frontend
npm ci
npm run dev
```

Open <http://localhost:3000>.

### Settings

The API reads these from the environment. `docker compose` takes them from `.env`.

| Variable | Default | What it does |
| --- | --- | --- |
| `DATABASE_URL` | none, required | PostgreSQL connection string. Compose builds it for you. |
| `FRONTEND_ORIGINS` | `http://localhost:3000` | Sites whose pages may call the API, comma-separated |
| `SCAN_RATE_LIMIT` | `10` | Scans per visitor per minute |
| `TRUSTED_PROXY_HOPS` | `0` | Proxies in front of the API. `1` on Cloud Run. |

The front end reads one, **when it is built**: `NEXT_PUBLIC_API_BASE_URL`, the API's address
(default `http://localhost:8000`).

### Tests

The back end needs Python 3.12 or newer. Tests run on in-memory SQLite, so no database is needed:

```
cd backend
python -m venv .venv
.venv\Scripts\activate            # macOS and Linux: source .venv/bin/activate
pip install -c requirements.lock -e ".[dev]"
pytest
```

The front end:

```
cd frontend
npm test
npm run lint
npm run typecheck
```

CI also runs the back-end tests on PostgreSQL, builds the Docker stack, and checks the code with
ruff, Bandit, pip-audit and npm audit.

## Security

AccessScan opens whatever URL a stranger types in, then shows them HTML from that page. Both are
risky, and most of the security work is about those two things.

**Fetching untrusted URLs.** Without checks, someone could use the server to reach private
systems, such as a cloud provider's credentials service at `169.254.169.254` (server-side request
forgery, or SSRF). The [fetcher](backend/src/accessscan/fetcher.py):

- allows only `http` and `https`, on ports 80 and 443, with no username or password in the URL;
- looks up the host and refuses it if **any** of its addresses isn't public: private, loopback,
  link-local, multicast or reserved, including IPv4 addresses hidden inside IPv6 ones;
- connects only to the addresses it just checked, so a site can't pass the check and then switch to
  a private address (DNS rebinding);
- follows at most 5 redirects, and repeats every check on each one;
- gives up after 10 seconds in total, so a deliberately slow server can't hold up a scan;
- accepts only `text/html`, and stops at 2 MB, counting the bytes that arrive instead of trusting
  the size the server claims. A compressed page is unpacked a little at a time and held to the same
  limit, so a tiny file can't expand to fill the server's memory.

**Showing untrusted HTML.** HTML from a scanned page is only ever displayed as text. If a bug ever
broke that, a strict [Content-Security-Policy](frontend/src/lib/csp.ts) is the second line of
defense:

- Scripts run only if they carry a random value (a nonce) that is new in every response, so an
  injected script doesn't run.
- Pages can connect only to this site and the API, which makes it hard to send data elsewhere.
- Pages can't be framed by other sites, which prevents clickjacking.

The nonce has a cost: pages are rendered for each request instead of once at build time. CI checks
that every script in the built app has its nonce, because a page without them would load and then
do nothing.

**Everything else:**

- The rate limit can't be dodged with a forged `X-Forwarded-For` header, and one IPv6 network
  counts as one visitor.
- Other websites can't call the API from a visitor's browser (CORS).
- There are no secrets in the repository, and the API won't start without its database setting.
- The container runs as a non-root user, and dependency versions are pinned.
- CI scans the code and its dependencies. It has read-only access, and its actions are pinned to
  exact commits.

The known gaps are under [Known limitations](#security-gaps).

## Measurements

Measured on 2026-12-04 over 22 hand-picked pages: 14 real sites, and the W3C's "Before and After"
demo in its broken and repaired versions. The API and PostgreSQL ran in Docker on a laptop (Intel
Core Ultra 7 255HX). The scripts are in [`backend/scripts/`](backend/scripts/).

**Speed,** over 110 scans each. A new scan includes downloading the page:

| | Median | 95th percentile |
| --- | --- | --- |
| New scan | 187 ms | 782 ms |
| Cached scan | 6 ms | 8 ms |

**Agreement with [axe-core](https://github.com/dequelabs/axe-core),** the standard accessibility
engine, on the same HTML. Two tools agree on a page when both flag it or neither does:

| | Agreement |
| --- | --- |
| All pages, for the 12 checks both tools have | 97% (256 of 264) |
| Only where at least one tool found something | 79% (31 of 39) |

The second number is the more honest one, because most pages pass most checks. The 8 disagreements
are explained under [False alarms and misses](#false-alarms-and-misses).

## Known limitations

Automated checks find only some accessibility problems. Use AccessScan as a first pass, then test
with a keyboard and a screen reader.

### Color contrast isn't checked

Low contrast between text and its background is a common accessibility problem, and **AccessScan
does not check for it. A page can score 100 and still have text that is hard to read.** On the 22
pages above, axe-core found contrast failures on 7.

The reason is that contrast can't be worked out from HTML alone. WCAG compares the color of the
text with the color behind it *as they appear on screen*, and that depends on things AccessScan
never sees:

- **Stylesheets.** Colors are mostly set in CSS files, which AccessScan doesn't download. Even with
  them, it would have to work out which rule wins for every element.
- **What is behind the text.** That can be another element, a photo, a gradient, or something
  half-transparent. You only know after the page is laid out and drawn.
- **Text size and weight.** Normal text needs a contrast of 4.5:1. Large text, or bold text that is
  a bit smaller, needs only 3:1.
- **State.** Colors change on hover, on focus, in dark mode, at different screen widths, and when
  JavaScript runs.

Answering that takes a real browser, and AccessScan doesn't use one on purpose. A browser would
make scans slower and the server much bigger. It would also run the scanned page's JavaScript and
fetch its files, which would bypass the [safe fetcher](#security).

Checking only the colors written directly in the HTML was an option too, but it would be misleading.
It would miss nearly all of the text, and a clean result would look like a pass.

**What to use instead:** [axe DevTools](https://www.deque.com/axe/devtools/) or Lighthouse (built
into Chrome and Edge) to check a whole page, or the
[WebAIM contrast checker](https://webaim.org/resources/contrastchecker/) for one pair of colors.

### Other things it doesn't check

- **Anything built by JavaScript.** AccessScan reads the HTML the server sends. A page that is
  mostly drawn in the browser will look almost empty.
- **Anything that needs a person.** It can tell that an image has alt text, not whether the text is
  right. Keyboard use and focus order aren't checked either.
- **Some ARIA roles.** `<div role="button">` and `<div role="heading">` aren't treated as buttons
  and headings.
- **Embedded players.** A YouTube video in a frame isn't checked for captions.

### Pages it can't scan

- Pages behind a login, and sites that refuse automated visitors (Wikipedia answers 403).
- Pages over 2 MB, and pages served as XHTML instead of `text/html`.
- Pages from a server that insists on Brotli or Zstandard compression. AccessScan asks for none, and
  accepts gzip or deflate.

### False alarms and misses

These explain all 8 disagreements with axe-core:

- **Content hidden by a stylesheet** (3 of 8). AccessScan recognizes `hidden`, `aria-hidden` and
  inline styles on the element itself. It doesn't read stylesheets, so it can flag a hidden button
  or count a hidden heading. It also doesn't look at whether a parent element is hidden.
- **Layout tables** (3 of 8). A table used only for positioning is flagged unless it has
  `role="presentation"`.
- **Muted background videos** (2 of 8). AccessScan skips a muted video with no controls, because it
  can't play sound. axe-core asks for a review.

Captions that are part of the video picture, or inside the media file, can't be seen either, so
those videos are flagged.

### Privacy

**Reports are public.** Anyone can look up a site's history, which links to every report for that
site. So don't scan a private link.

AccessScan [hides what it can recognize](backend/src/accessscan/privacy.py):

- **Everything after the "?" in a URL,** which can hold a secret such as a password-reset token. It
  goes to the site being scanned and nowhere else: not into the database, a log or an error
  message. Reports and histories say when something was hidden.
- **Private parts of a report's HTML snippets:** what's after the "?" in any URL, what's already
  filled in on a form, and values of eight characters or more that the page repeats from its own URL.

It can't recognize a secret anywhere else in a URL, because `/reset/abc123` looks like any other path.
Nor can it recognize personal details in the text of a page.

### Security gaps

- **One instance only.** The rate limit and cache live in memory, so the API has to run as a single
  instance. That limits how much traffic it can take, and a flood from many addresses could
  overwhelm it.

## Deploy it

[DEPLOYMENT.md](DEPLOYMENT.md) is a step-by-step guide for Vercel, Google Cloud Run and Neon. It
assumes no experience with any of them.

## License

[MIT](LICENSE)
