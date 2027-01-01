# CLAUDE.md

Orientation for Claude Code (and any other future maintainer) working in this repository. Keep this file up-to-date as the codebase evolves.

## What this repo is

The Django site behind <https://literature.learnche.org> — a personal literature catalogue: journal publications, books, conference proceedings, and theses, with authors, tags, and (where licensing permits) downloadable PDFs. Originally written in 2010 against Django 1.x / Python 2 with django-haystack on Whoosh/Xapian, it went defunct mid-2010s. As of 2026 it is being revived and modernized in stages: Django 5.2 / Python 3.11 / Postgres / Docker Compose on Hetzner, on the same VPS as <https://openmv.net>, behind the same Caddy + Cloudflare stack.

The sister project at `kgdunn/Django-dataset-download-app` (openmv.net) is the architectural template for this revival — repo layout, settings split, Dockerfile, CI/CD workflows, backup script, and security middleware are all ported from there.

**Revival status** — this section is the authoritative tracker; update it on every PR that lands a phase. Phases are defined in `/root/.claude/plans/we-have-this-code-validated-brooks.md` (the original revival plan) and re-summarized in `RELEASES.md`.

| Phase | Title                                                | Status   |
| ----- | ---------------------------------------------------- | -------- |
| 0     | Repo hygiene baseline (this file, pyproject, Makefile) | in progress |
| 1     | Python 2 → 3 + Django 1.11 → 5.2 port                | pending  |
| 2     | Settings split + middleware + .env.example           | pending  |
| 3     | Drop Haystack, add Postgres FTS (Stage 1 search)     | pending  |
| 4     | Trim PageHit (drop UA/IP) + drop IP gate on download | done     |
| 5     | Remove public PDF download (copyright); add bleach   | done     |
| 6     | Templates modernization (design tokens, MathJax, mobile) | done     |
| 7     | Dockerize (Dockerfile + compose dev/prod)            | done     |
| 8     | Tests + CI workflow + Dependabot                     | done     |
| 9     | Hetzner provisioning + deploy workflow               | done     |
| 10    | Data import from legacy dump                         | done     |
| 11    | S3 nightly backups                                   | done     |
| 12    | pgvector semantic search (Stage 2)                   | pending  |
| 13    | Knowledge graph (citations, co-authorship)           | pending  |
| 14    | Meilisearch sidecar (Stage 3)                        | pending  |
| 15    | RELEASES.md + release workflow + CI-gated deploy     | done     |

The site is **not yet in production** at the time of writing — Phase 9 landed the deploy *automation*, but the actual host bootstrap (Cloudflare DNS, Origin Cert, Caddy server block, SSH deploy key) is a manual one-time runbook in [`docs/deploy.md`](docs/deploy.md) and is the operator's call to execute. Once `https://literature.learnche.org/healthz` returns 200 the site is live and the openmv-style "live site cannot break" rule applies; until then the staging hostname `test.literature.learnche.org` is the rehearsal target.

## Project shape

- **Project**: `literature/` (settings package, URL conf, WSGI/ASGI). Settings live under `literature/settings/` — `base.py` (shared), `dev.py` (local Postgres + DEBUG=True), `prod.py` (Postgres + DEBUG=False + Caddy proxy headers + HSTS + secure cookies), `ci.py` (GitHub Actions — derives from `prod.py` and disables HTTPS-only middleware so the Django test client works). Both `dev` and `prod` target Postgres so the search/FTS/pgvector code paths are exercised the same way locally and in production; the only behavioural difference is `DEBUG`, `ALLOWED_HOSTS`, and the proxy/secure-cookie flags.
- **Apps**:
  - `items/` — the literature catalogue itself.
  - `tagging/` — a small home-grown `Tag` model (predates django-taggit; not vendored from `django-tagging`).
  - `pagehit/` — privacy-respecting view counter (Phase 4 trimmed the historical UA/IP columns).
  - `pages/` — front page, about page, search page. Has no models.
  - `kg/` — knowledge graph (citations, co-authorship). Created in Phase 13.
- **Models**:
  - `items.Item` — abstract-ish base. Multi-table inheritance: subclasses `JournalPub`, `Book`, `ConferenceProceeding`, `Thesis` each create their own DB table joined to `Item` via an implicit OneToOne. Item fields: `title`, `slug`, `item_type` (`thesis|journalpub|book|conferenceproc`), `year`, `doi_link`, `web_link`, `abstract`, `date_created` (`auto_now=True`), `pdf_file` (`upload_to=literature/pdf/{slug[0]}/{slug}.pdf`; **admin-only by default**), `pdf_is_public` (BooleanField, `default=False` — the per-item override added in v1.4.0 that exposes `pdf_file` to visitors via the gated `view_pdf` view; off for every copyright-restricted PDF), `other_search_text` (free-text search bucket — auto-extracted from the PDF or hand-curated). Phase 5 dropped the legacy `private_pdf` and `can_show_pdf` flags along with the unconditional public `download_item` view (copyright restriction; PDFs are admin-internal unless `pdf_is_public` is ticked, and otherwise consumed only by `__extract_extra__` for FTS extraction). v1.1.0 dropped the legacy `show_abstract` boolean — abstracts now render on the detail page whenever the field is non-empty, no per-item opt-in gate. Custom manager `LatestItemManager` orders by `-date_created`.
  - `items.Author` — `first_name`, `middle_initials`, `last_name`, `slug` (auto-generated via `utils.unique_slugify`).
  - `items.AuthorGroup` — through-table for `Item.authors` M2M, carries `order` (IntegerField) so author position is preserved.
  - `items.School`, `items.Journal`, `items.Publisher` — lookup tables, all with `name` + auto-`slug`.
  - `items.JournalPub` — adds FK `journal`, `volume`, `page_start`, `page_end`. `full_citation()` returns HTML.
  - `items.Book` — adds FK `publisher`, M2M `editors`, `volume`, `series`, `edition`, `isbn`.
  - `items.ConferenceProceeding` — adds M2M `editors`, `conference_name`, `page_start`/`page_end`, `organization`, `location`, FK `publisher` (nullable).
  - `items.Thesis` — adds `thesis_type` (`masters|phd`), FK `school`, M2M `supervisors`.
  - `tagging.Tag` — `slug` (unique, auto-generated), `name`, `description`. Reverse M2M from `Item.tags`.
  - `pagehit.PageHit` — holds only `(item, item_pk, datetime, extra_info)` after Phase 4 dropped the legacy `ua_string` and `ip_address` columns (migration `0003_drop_pagehit_pii`). Two columns power the visible features: top-N most-viewed lists and the per-item view count on the detail page. Rows are kept indefinitely; the schema itself no longer holds any user-identifying data so retention is privacy-safe.
  - `kg.Citation`, `kg.ExternalReference`, `kg.CoauthorshipEdge` — Phase 13.

- **Views** (`items/views.py`, `pages/views.py`):
  - `pages.front_page` — `/` — homepage. Renders 10 latest items + a search box.
  - `pages.about_page` — `/about` — static about page.
  - `pages.healthz` — `/healthz` — plain-text liveness probe (always returns `ok`, `Cache-Control: no-store`, no DB hit). Consumed by the Dockerfile `HEALTHCHECK` and `bin/deploy-impl.sh`'s post-deploy sanity curl.
  - `pages.search` — `/search?q=<terms>` — search results. After Phase 3, this is the canonical Postgres-FTS endpoint (whitespace-AND tokens, weighted `SearchVector` over title/abstract/other_search_text (stored in `Item.search_vector`) plus the issue-#33 subclass fields + `TrigramSimilarity` for fuzzy author matching). Pre-Phase 3, this is a Haystack passthrough. Empty / missing `q` returns the front page.
  - `items.show_items` — `/item/show-all`, `/item/<view>/<slug>/`, `/item/pub-by-year/<year>/` — paginated list view, parameterized by `what_view` (`all`, `tag`, `author`, `journal`, `pub-by-year`, `show`). There is no `sort` branch.
  - `items.view_item` — `/item/<id>/<slug>` (slug optional) — detail page. Renders a "View PDF" link only when `item.pdf_is_public` and `item.pdf_file` are both set.
  - `items.view_pdf` — `/item/<id>/pdf` (URL name `lit-public-pdf`) — the gated public-PDF endpoint added in v1.4.0. Streams `Item.pdf_file` inline (`Content-Type: application/pdf`, `as_attachment=False`) **only** when `Item.pdf_is_public=True` and a `pdf_file` is attached; otherwise 404. Default-off, so the catalogue stays default-deny per item; copyright-restricted PDFs simply leave the box unticked. Registered *before* the `lit-view-item` catch-all in `items/urls.py` so `/item/<id>/pdf` doesn't get swallowed as a slug.
  - `items.__extract_extra__` — `/item/__extract_extra__/<id>` — admin-only endpoint (gated on `request.user.is_authenticated`) that runs `pdfplumber` over `Item.pdf_file` and writes the extracted text into `Item.other_search_text` so the Postgres FTS pipeline (Phase 3) can index it. The PDF bytes never leave the gunicorn worker.

  - **The only public PDF path is the gated `view_pdf` view.** Phase 5 removed the *unconditional* `items.download_item` and the `lit-download-pdf` URL name; v1.4.0 added back a narrow, default-off path via `Item.pdf_is_public` + `view_pdf`. Outside of an explicitly-ticked item, `Item.pdf_file` is admin-only storage consumed only by `__extract_extra__` for FTS extraction. The Caddy `/media/literature/pdf/*` path stays excluded from the static `file_server` rule in production (public PDFs go through `view_pdf`, never the static path) — see "Production deployment" below.
  - `items.__extract_extra__` — admin-only endpoint that runs the PDF text extractor (`pdfplumber` after Phase 1; `pdfminer` before) and writes the result into `Item.other_search_text`.

- **Templates** (`templates/` + per-app `{app}/templates/{app}/`):
  - `templates/base.html` — site layout, mirroring openmv's design system: design-token CSS (light + dark theme) in `literature/static/literature/site.css`, IBM Plex Sans/Serif/Mono via Google Fonts. Includes the `<meta viewport>` for mobile, a tri-state theme toggle (light / dark / auto, persisted in `localStorage`, driven by the static `theme-preload.js` / `theme-toggle.js`), and — since issue #79 — a **self-hosted MathJax 3.2.2 SVG bundle** (`literature/static/literature/vendor/tex-mml-svg.js`, configured by the static `mathjax-config.js`) for `\(...\)` LaTeX in abstracts. The SVG bundle embeds all glyph paths, so it fetches no web fonts at runtime. ECharts 5.6.0 (the tag/author sparkline) is likewise self-hosted at `vendor/echarts.min.js`. Both were vendored off `cdn.jsdelivr.net` (#79) so the CSP `script-src` is a bare `'self'` — the only remaining off-origin allowances are Google Fonts (`style-src`/`font-src`). Provenance + refresh steps live in `literature/static/literature/vendor/README.md`.
  - `templates/404.html`, `templates/500.html` — error pages.
  - `pages/templates/pages/front-page.html` — homepage. Five portals (Recently added, Tag cloud, Most viewed, Browse by year, Top search terms) inside a `.lit-portal-grid` (1-col on mobile, 2-col ≥768 px). The "Browse by year" entries come from a `Count`-annotated queryset built in `pages.front_page` (top 15 most-recent years).
  - `pages/templates/pages/about-page.html` — about.
  - `items/templates/items/show-entries.html`, `entries_list.html`, `_item_row.html`, `item.html`, `show-tag-cloud.html` — list, detail, row partial, and tag-cloud renderings. `entries_list.html` renders a `<table class="lit-items-table">` with title / authors / year / tags columns; on viewports under 768 px, the CSS reflows it into stacked cards via `display: block`. `_item_row.html` is the per-row partial (used by both the regular item list and the search-results page). `item.html` is the detail page; the abstract section (after v1.1.0) renders whenever `Item.abstract` has content, via the bleach allowlist + MathJax pipeline. It carries a top topbar (Previous / Back to home / Next) and, since v1.6.0, a bottom-of-page repeat of just the Previous / Next chips (`.detail-topbar--bottom`, same `item.previous_item` / `item.next_item` pk±1 properties, no "home" chip) so navigation is reachable after scrolling.
  - `pages/templates/pages/search.html` — search results page. Embeds the search form at top, then the `lit-search__results-note` description, then `entries_list.html` for the rows. Replaces the Haystack-era `templates/search/*` (deleted in Phase 3).
  - `pages/templates/pages/about-page.html` — static "About" page; explicitly notes that PDFs aren't downloadable.

- **Custom template tags**: `items/templatetags/extra_tags.py` defines `sanitise_markup` (passes admin-authored HTML through `bleach` with a small allowlist before rendering). Used in `item.html` to render `Item.abstract` (the only field where an admin can paste arbitrary HTML). The bleach allowlist matches openmv's: `a, b, i, em, strong, sub, sup, code, br, p, span, ul, ol, li, dl, dt, dd`. LaTeX written as `\(...\)` survives the filter because bleach treats backslashes and parentheses as text; MathJax then renders it client-side.

- **Project-local middleware**: `literature/middleware.py` (after Phase 2) defines `SecurityHeadersMiddleware`, which sets `Content-Security-Policy`, `Permissions-Policy`, and `Cross-Origin-Opener-Policy` on every response. Wired into `MIDDLEWARE` in `base.py` immediately after Django's `SecurityMiddleware`.

- **Admin**: registered in `items/admin.py`, `tagging/admin.py`, `pagehit/admin.py`. `PageHitAdmin` is read-only (`readonly_fields` covers every column, `has_add_permission` returns `False`) — the table is an append-only audit log written exclusively by `pagehit.views.create_hit`. `date_hierarchy = "datetime"` + `list_filter = ("item",)` keep the change-list scoped without loading the whole table.

## How it runs

- `make debug` runs `collectstatic --no-input`, `migrate`, `createcachetable`, then `runserver 8080 --nostatic`.
- Settings read **process environment first**, then fall back to a `.env` file via `python-dotenv` if one exists (Phase 2+). The `env()` and `env_list()` helpers in `literature/settings/base.py` encapsulate this. `SECRET_KEY` is the only universally required key; `prod.py` additionally requires the `POSTGRES_*` + `SQL_*` keys. Either layer (env or `.env`) can supply them — handy for containers, CI, and ad-hoc overrides.
- Which DB / hosts / DEBUG flag you get depends on `DJANGO_SETTINGS_MODULE`:
  - `literature.settings.dev` (default in `manage.py`, `wsgi.py`, `asgi.py`, `pyproject.toml` pytest) → Postgres via `POSTGRES_*` + `SQL_*` keys (defaults: `literature/literature/literature@127.0.0.1:5432`), `DEBUG=True`, `ALLOWED_HOSTS` from `$ALLOWED_HOSTS` (default `127.0.0.1,localhost`).
  - `literature.settings.prod` (forced by `docker-compose.prod.yml`'s `web.environment` block) → Postgres via `POSTGRES_*` + `SQL_*` keys, `DEBUG=False`, `ALLOWED_HOSTS` from `$ALLOWED_HOSTS` (default `.literature.learnche.org,127.0.0.1`), `SECURE_PROXY_SSL_HEADER` + `CSRF_TRUSTED_ORIGINS` for Caddy.
  - `literature.settings.ci` (forced by `.github/workflows/ci.yml` for the pytest step) → re-exports prod, then turns off `SECURE_SSL_REDIRECT` / HSTS / secure-cookie flags so the Django test client (which uses HTTP) doesn't hit a 301. Same Postgres `POSTGRES_*` + `SQL_*` env vars as prod, supplied by the workflow against the `postgres:16-alpine` service.

## Running locally

Two paths:

**Native (uv):**
```bash
cp .env.example .env   # edit SECRET_KEY
uv sync --dev
make debug             # collectstatic + migrate + createcachetable + runserver:8080
```

**Docker compose (`make docker-up` — Phase 7+; will run Postgres + runserver in containers):**
```bash
cp .env.example .env   # set SECRET_KEY
make docker-up         # docker compose up --build
```

Both paths use `literature.settings.dev` and serve <http://127.0.0.1:8080/>. To rehearse the production stack (Postgres + gunicorn + `literature.settings.prod`), use `docker compose -f docker-compose.prod.yml up --build` instead.

## Production deployment (Hetzner)

Architecture (per `docs/deploy.md`):

```
Cloudflare (proxied, orange cloud) ──HTTPS──> Caddy on Hetzner host (TLS terminator + static)
                                                ├── /static/*          → ./data/static/  (file_server)
                                                ├── /media/*           → ./data/media/   (file_server, PDFs)
                                                ├── /robots.txt etc.   → ./data/public/
                                                └── everything else    → 127.0.0.1:8002 → gunicorn (Docker)
                                                                                          ├── postgres (Docker, 127.0.0.1:5435)
                                                                                          └── meilisearch (Docker, 127.0.0.1:7701, Phase 14)
```

- **VPS**: same Hetzner Cloud Ubuntu 24.04 host that runs openmv.net and Factori.al. The literature stack coexists via offset ports (gunicorn `:8002`, postgres `:5435` — openmv uses `:8001/:5434`) and the shared host-installed Caddy.
- **Code path**: `/home/deploy/literature/repo/` — git checkout of `main`.
- **Compose file**: `docker-compose.prod.yml` runs two services bound to loopback only — `web` (gunicorn on `127.0.0.1:8002`) and `db` (`postgres:16-alpine` on `127.0.0.1:5435`). Phase 14 adds `meilisearch` on `127.0.0.1:7701`.
- **Compose project name**: both compose files pin `name: literature` at the top — load-bearing for sibling-stack isolation (without it Compose defaults the project to the directory basename `repo`, which collides with openmv's `/home/deploy/openmv/repo/`) and for the on-disk Postgres volume name (`literature_literature_postgres_data`). The migration playbook for "what to do if the project name ever changes" lives in [`docs/deploy.md`](docs/deploy.md) under "Compose project name and on-disk volumes".
- **Bind-mounted data dirs** (under `/home/deploy/literature/repo/data/`):
  - `media/` — Django uploads served by Caddy and mounted into the container as `/app/media`. **This is the PDF library — irreplaceable.** Always backed up to S3.
  - `static/` — `collectstatic` output, mounted as `/app/static`. Re-populated by the `web` container's startup command. Not backed up (regenerated).
  - `public/` — the small files Caddy aliases directly (`robots.txt`, `favicon.ico`).
- **`.env`** is loaded into the container's process environment via `env_file: .env` in `docker-compose.prod.yml`, and the same file is also bind-mounted at `/app/.env:ro`. Mirrors the openmv setup. Never commit `.env`.
- **`DJANGO_SETTINGS_MODULE=literature.settings.prod`** is set on the `web` service in `docker-compose.prod.yml`; this is what selects the prod-only DB / hosts / proxy headers.
- **Caddy config**: `/etc/caddy/Caddyfile` on the host (shared with openmv and Factori.al). Apply a change with `sudo systemctl restart caddy`; a reload fails, as the admin API is off (validate first as the caddy user: `sudo -u caddy caddy validate --config /etc/caddy/Caddyfile`; as root it makes log files that Caddy cannot write).
- **TLS**:
  - `literature.learnche.org` uses a **Cloudflare Origin Certificate** at `/etc/caddy/origin-certs/literature.learnche.org/`. Cloudflare's edge serves a public-trusted cert to visitors and re-encrypts to origin in `Full (strict)` mode. The `learnche.org` apex points at a different server entirely; only the `literature` subdomain record sits on Hetzner.
  - `test.literature.learnche.org` uses a Let's Encrypt certificate that Caddy manages. It needs a site block of its own with `tls force_automate` (Caddy 2.10 or newer). Without that line Caddy serves the Cloudflare certificate, as that covers `*.literature.learnche.org`, and browsers and Python reject it (openmv issue #89). It must stay **DNS-only** (grey cloud) in Cloudflare so the HTTP/TLS challenge can reach origin directly.
- **DNS**: `learnche.org` is a Cloudflare-hosted zone. Add A/AAAA `literature` (proxied) and `test.literature` (DNS-only) pointing at the Hetzner IPs `178.104.167.195` / `2a01:4f8:1c19:2380::1`.
- **Auto-deploy**: every push to `main` fires `.github/workflows/ci.yml`; on **successful** completion of CI, `.github/workflows/deploy.yml` chains via `workflow_run` and SSHes into Hetzner via a forced-command key, triggering `bin/deploy-impl.sh`. **A failing CI run does NOT deploy.** The deploy script runs `docker compose -f docker-compose.prod.yml up -d --build` (which in turn runs `migrate --noinput` + `collectstatic --noinput` on container start, then boots gunicorn) and sanity-curls `127.0.0.1:8002/healthz`. Manual `workflow_dispatch` (rollback / forced redeploy) fires unconditionally and bypasses the CI gate.
- **Manual deploy** (rollback, hotfix, debugging): from `/home/deploy/literature/repo/`, run `git pull && docker compose -f docker-compose.prod.yml up -d --build` directly.

## Backups

Off-host backups go to AWS S3 — same bucket as openmv (`kgd-backups`) under prefix `literature/`, deliberately a different cloud provider / account from Hetzner so a compromise of one doesn't reach the other. The Hetzner-side script is `bin/backup-literature.sh`; it runs nightly under `deploy` from cron and does three things:

1. **Postgres dump** of the running `db` container via `docker compose -f docker-compose.prod.yml exec -T db pg_dump --clean --if-exists`, gzipped, uploaded to `s3://$BACKUP_S3_BUCKET/$BACKUP_S3_PREFIX/db/daily/db_literature-YYYY-MM-DD.sql.gz`. Same dump copied to `db/monthly/` on the 1st of each month and `db/yearly/` on Jan 1.
2. **`aws s3 sync`** of `data/media/` → `…/media/` and `data/public/` → `…/public/`. No `--delete` flag — an accidental local rm or detached bind mount must not propagate to the off-host copy. **`data/media/` is the PDF library; this is the irreplaceable bytes.** `data/static/` is intentionally **not** backed up because `collectstatic` regenerates it on every container start.
3. **Retention pruning** by S3 `LastModified`: `db/daily/` keeps 15, `db/monthly/` keeps 12, `db/yearly/` is never pruned.

S3 layout:

```
s3://$BACKUP_S3_BUCKET/$BACKUP_S3_PREFIX/
├── db/
│   ├── daily/    db_literature-2026-05-08.sql.gz   (≤15)
│   ├── monthly/  db_literature-2026-05.sql.gz      (≤12)
│   └── yearly/   db_literature-2026.sql.gz         (∞)
├── media/        mirror of data/media/
└── public/       mirror of data/public/
```

The IAM principal for these keys is scoped to the `literature/*` prefix only — same pattern as openmv but a separate IAM user with a separate access key, so a leak in either stack can't reach the other. Bucket versioning + SSE-S3 are on. Full step-by-step (AWS bucket + IAM, Hetzner install, smoke-test, restore drill, troubleshooting) is in [`docs/backup.md`](docs/backup.md).

Cron entry (run as `deploy`):

```
35 22 * * *  /home/deploy/literature/repo/bin/backup-literature.sh \
    >> /home/deploy/literature/backups/backup.log 2>&1
```

The 22:35 schedule is intentionally one hour offset from openmv's 21:35 to spread S3 upload load. The script is *not* installed automatically by `bin/deploy-impl.sh`; cron lives outside the repo because its presence and schedule are operational state, not application state.

Meilisearch (Phase 14+) is **not** backed up — its index is rebuildable from Postgres via `manage.py reindex_meilisearch`. Document in CLAUDE.md if that ever changes.

## Search architecture

Three stages, layered:

1. **Postgres FTS** (Phase 3 — Stage 1, canonical) — `pages.search` builds a weighted `SearchVector` over `Item.title` (A), `Item.abstract` (B), `Item.other_search_text` (C), plus the subclass-specific fields added for issue #33 — `journalpub__journal__name` (B), `book__isbn` (C), `conferenceproceeding__conference_name` (B), `conferenceproceeding__organization` (C), `conferenceproceeding__location` (C), `incollection__book_title` (B) — ranked with `SearchRank` (`cover_density=True`, issue #15), OR-joined with `__trigram_similar` on author last names for fuzzy author matching. Uses `SearchQuery(..., search_type='websearch')` so bare terms AND, quoted phrases preserve order, and `-foo` excludes. Backed by `CREATE EXTENSION IF NOT EXISTS pg_trgm` (`items` migration `0004_pg_trgm`). The first three are stored ready made in `Item.search_vector`, a `GeneratedField` that Postgres recomputes on every save (v1.6.8; before that each search parsed every PDF's text again, once per author, and took about 5 s). `ItemManager` defers that column, so only the search query reads it. Saving an item whose text gives a vector over 1 MB fails ("string is too long for tsvector"). No GIN index: the filter is `rank > 0`, which cannot use one, and with the stored vector a search takes under 0.1 s.

2. **pgvector** (Phase 12 — Stage 2, semantic) — `Item.embedding` (`vector(N)`, dimension TBD by model choice). HNSW index. Embeddings produced in batch via an external API (Voyage / OpenAI / similar — model decided when Phase 12 PR opens). `manage.py rebuild_embeddings --batch-size 100` is idempotent and resumable. Detail page surfaces a "Similar papers" panel via `Item.objects.exclude(pk=item.pk).order_by(L2Distance("embedding", item.embedding))[:5]`.

3. **Meilisearch sidecar** (Phase 14 — Stage 3, instant-typing UX) — `meilisearch:v1.x` container on `127.0.0.1:7701`. `manage.py reindex_meilisearch` batch-pushes Item documents (title, abstract, authors[], tags[], year, journal). Triggered on save via a Django signal. The front-page search box becomes as-you-type via a small Django proxy view (master key never leaves the server). Postgres FTS remains the canonical fallback for `?q=` deep-link URLs.

Until Phase 3 lands the search path is the legacy Haystack/Whoosh/Xapian stack, which is broken on modern Python. Don't try to fix Haystack — replace it.

## Knowledge graph (Phase 13)

`kg/` app with `Citation(source: FK Item, target: FK Item)` for known-local edges and `ExternalReference(item: FK Item, openalex_id, doi, title)` for cited works that aren't in the local corpus. `manage.py enrich_from_openalex` walks every `Item` with a DOI, pulls its references from OpenAlex (Crossref as fallback), matches to local Items by DOI, and inserts edges. `CoauthorshipEdge(author_a, author_b, weight)` is a materialized view refreshed nightly from `AuthorGroup`. Detail-page panels surface "References" (outgoing edges) and "Cited by" (incoming).

## Gotchas worth knowing before editing

1. **Multi-table inheritance on `Item`.** `JournalPub`, `Book`, `ConferenceProceeding`, `Thesis` each have their own DB table joined to `Item` via an implicit OneToOne. `Item.objects.all()` returns the parent rows; `JournalPub.objects.all()` joins. When iterating in templates, use the typed model if you need the subclass-specific fields (`full_citation()` differs per subclass). Avoid `Item.objects.select_subclasses()` patterns — the codebase doesn't use `django-model-utils` and there's no need for it; the subclass is reachable via `item.journalpub`/`item.book`/etc. when `item.item_type` says so.

2. **Legacy PDF layout: in-DB paths and on-disk paths drifted apart.** The 2018-09-11 backup of `literature.connectmv.com` had `Item.pdf_file` values that already started with `literature/pdf/<slug[0]>/<slug>.pdf` (i.e. *no* leading `media/`), but the actual PDF bytes lived under `<legacy MEDIA_ROOT>/pdf/<slug[0]>/<slug>.pdf` — no `literature/` subdirectory. The `manage.py import_legacy_dump` command does an unconditional `pdf_file = pdf_file.removeprefix("media/")` (`items/management/commands/import_legacy_dump.py:367`) — that's a no-op for this dump, but kept for older dumps that *did* have the prefix. The bridge for the on-disk mismatch is a one-level rsync remap: source `…/media/pdf/` → destination `data/media/literature/pdf/` (trailing slash on source, so the contents land under the new `literature/pdf/...` tree the in-DB paths point at). Full rsync runbook in [`docs/data-import.md`](docs/data-import.md). Ad-hoc remediation if you ever import a stale dump that *did* have a `media/` prefix in the DB: `UPDATE items_item SET pdf_file = regexp_replace(pdf_file, '^media/', '') WHERE pdf_file LIKE 'media/%';`. The new `upload_to` for fresh admin uploads keeps the `literature/pdf/<slug[0]>/<slug>.pdf` shape, so legacy and new uploads coexist on the same tree.

3. **PDFs are admin-only by default; the only sanctioned public path is the per-item `pdf_is_public` override.** Phase 5 removed the *unconditional* `items.download_item` and the `lit-download-pdf` URL name, plus the legacy `Item.private_pdf` / `Item.can_show_pdf` flags. v1.4.0 reintroduced a narrow, **default-off** override: `Item.pdf_is_public` (BooleanField, `default=False`) + the gated `items.view_pdf` view (`/item/<id>/pdf`, URL name `lit-public-pdf`). `view_pdf` 404s unless the item has `pdf_is_public=True` **and** a `pdf_file`; only then does it stream the bytes inline from the gunicorn worker. **Default-deny is the invariant** — every item stays non-downloadable until an admin ticks the box for a specific, copyright-cleared document. The catalogue still holds copyright-restricted PDFs uploaded for FTS extraction (`__extract_extra__` reads the bytes and writes the text into `Item.other_search_text`); those stay unticked. **Don't bypass the flag:** never add a view/template that returns `Item.pdf_file.read()` or links to `/media/literature/pdf/...` without checking `pdf_is_public` first, never reuse the dead `lit-download-pdf` name, and link to `{% url 'lit-public-pdf' item.pk %}` rather than a raw media URL. In production the Caddy server block in `docs/deploy.md` still 404s `/media/literature/pdf/*` (in front of the generic `/media/*` `file_server`): public PDFs are served *only* through `view_pdf`, never the static path, so the in-DB flag stays the single gate. **Blocked in development too:** the on-disk path is the *guessable* `literature/pdf/<slug[0]>/<slug>.pdf` shape (the slug comes straight off the public title), so a visitor who downloads one *public* PDF could otherwise reconstruct the media URL for a *non-public* item. Caddy stops that in production. With `DEBUG=True`, the only case in which Django itself serves `/media/`, `literature/urls.py` registers a `_block_media_pdf` view that hard-404s `^media/literature/pdf/` *before* the `static()` media handler, mirroring the Caddy rule. Net: the gated `view_pdf` is the **only** route to PDF bytes in all environments. Still don't link to `/media/literature/pdf/...` from any template — link to `{% url 'lit-public-pdf' item.pk %}`.

4. **`__extract_extra__` is admin-only via `request.user.is_authenticated`** — there is no per-permission gate. Anyone with a Django superuser/staff session can run it. That's the right level of access for an internal back-office tool, but if `pages.views` ever grew unauthenticated paths to log-in, this endpoint would inherit that surface; treat it as part of the admin trust boundary.

5. **Admin-authored markup in `Item.abstract` is passed through `bleach` at render time** by the `sanitise_markup` filter (lives in `items/templatetags/extra_tags.py`, registered as a Django template filter). Tags outside the allowlist (script, iframe, style, event handlers, javascript: URLs) are stripped. LaTeX in `\(...\)` survives because bleach treats backslashes and parentheses as text. App-built HTML (`Item.full_citation`, `Item.full_author_listing`, `Item.author_list_all_lastnames`) still uses `|safe` because it's assembled inside Python from already-trusted model fields; if that ever takes user input, route it through `sanitise_markup` instead. The detail-page template (`items/templates/items/item.html`) gates the abstract render on `{% if item.abstract %}` (v1.1.0); if you ever need to hide a specific item's abstract, clear the field rather than reintroducing a `show_abstract`-style boolean.

6. **`PageHit` table privacy.** Pre-Phase-4 the schema held `ua_string` and `ip_address`. Migration `pagehit/0003_drop_pagehit_pii` destroyed those columns, taking every existing value with them. There is no retention job because the schema itself no longer holds PII. If you ever restore a pre-Phase-4 backup, re-run `manage.py migrate` to re-trim it. `pagehit.views.create_hit` is the sole writer; the admin is read-only.

7. **`literature.urls` mounts `items.urls` as `r'item/'`** (no leading `^`). That technically matches `r'item/'` *anywhere* in the path, but Django's URL resolver is greedy from the start of `path_info`, so it works in practice. Don't tighten this without checking the legacy URL patterns above it.

8. **`literature.urls` mounts `pages.urls` as `r''`** (empty regex — also matches anywhere). The `pages.urls` patterns each anchor with `^`, so it only catches the routes that anchor. Any new top-level URL must go through `pages.urls`, not a direct mount in `literature.urls`, to keep this convention.

9. **`from local_settings import *` at the bottom of legacy `settings.py`** is a Python 2-style relative import that's broken on Python 3. Phase 1 + Phase 2 jointly remove this — the env-driven settings split makes `local_settings.py` redundant. If a legacy `local_settings.py` exists in a deploy, delete it.

10. **`Item.author_slugs` (legacy) calls `unicode()` and uses an `.encode('ascii', 'ignore')` chain.** This breaks on Python 3 (`unicode` is undefined). Phase 1 rewrites it to use `unicodedata.normalize("NFKD", ...).encode("ascii", "ignore").decode("ascii")` and `str()`. Don't restore the old form.

11. **`ForeignKey(...)` without `on_delete=` is a Django 2.0+ error.** Several legacy FKs (`AuthorGroup.author`, `AuthorGroup.item`, `JournalPub.journal`, `Book.publisher`, `Thesis.school`, `ConferenceProceeding.publisher`) need `on_delete=` added in Phase 1. Use `models.PROTECT` for `Author`/`Journal`/`Publisher`/`School` (lookup tables — deletion shouldn't cascade) and `models.CASCADE` for `AuthorGroup` (a join row owned by its `Item`).

12. **`from django.core.urlresolvers import reverse` is removed in Django 4.0.** Phase 1 swaps every occurrence (mainly `items/models.py`) for `from django.urls import reverse`.

13. **Haystack legacy paths.** `search_sites.py`, `items/search_indexes.py`, `templates/search/`, and the `'haystack'` entry in `INSTALLED_APPS` are all deleted in Phase 3. The `pages.search` view name `haystack_search` is preserved as a URL `name` so `{% url 'haystack_search' %}` in templates keeps working — the *view body* is rewritten, not the route name.

14. **`Item.doi_link_cleaned` calls `.lstrip('http://dx.doi.org/')`** which is a per-character strip, not a prefix strip. `.lstrip("hp:/dx.oirg")` would do the same thing. This is a latent bug; if a DOI happens to start with any of those characters (e.g. `10.1234`) it'll be eaten. Fix to `removeprefix("https://dx.doi.org/").removeprefix("http://dx.doi.org/").removeprefix("https://doi.org/").removeprefix("http://doi.org/")` in Phase 1 cleanup.

15. **Security review of the codebase will live in `docs/SECURITY.md`** once a security-review pass produces one (Phase 5 added the bleach filter and the no-PDF-downloads constraint, but the doc itself is deferred until a real audit lands). Until then, security-relevant decisions live in this CLAUDE.md "Gotchas" section and in PR descriptions.

## Tooling

- **Dependencies** are managed with [uv](https://docs.astral.sh/uv/). The source of truth is `pyproject.toml` + the committed `uv.lock`. There is no `requirements.txt`.
  - Install everything: `uv sync --dev`
  - Add a runtime dep: `uv add <pkg>`; dev dep: `uv add --dev <pkg>`
  - Refresh the lockfile after manual edits: `uv lock`
  - Audit installed deps for known CVEs: `uv run pip-audit` (added to dev group). CI fails on one that a newer version fixes, and lists those without a fix (v1.6.9).
  - Django is pinned `>=5.2.20,<5.3` (5.2 is the current LTS series; this project tracks LTS releases only).
  - Runtime deps include `bleach` for HTML sanitisation (Phase 5+) and `pdfplumber` for PDF text extraction (Phase 1+, replaces the legacy `pdfminer`).
- **Tests** run with `uv run pytest` (or `make test`). `pytest-django` is wired through `[tool.pytest.ini_options]` in `pyproject.toml`. Lives in `items/tests/`: `conftest.py` defines factory fixtures (`journalpub_factory`, `book_factory`, plus `author` / `journal` / `tag` / etc.); `test_models.py` covers `Author.full_name`, `Item.author_slugs` (incl. unicode → ASCII normalization), `Item.doi_link_cleaned` (4 prefix variants + the per-character-strip latent-bug regression), `Item.slug` / `full_citation` / `has_extra`; `test_views.py` smoke-tests the public routes — `/`, `/about`, `/healthz`, `/search?q=…` (title / abstract / author exact / author trigram-typo / no-match / numeric-id shortcut), `/item/<id>/<slug>` (200 + no Download-PDF UI + abstract-gate behaviour), `/item/<id>/` (canonical-URL 301), `/item/show-all`, `/item/pub-by-year/<year>/`, `/item/tag/<slug>/`, plus security-header presence and the negative tests pinning Phase-5's "no public PDF download" guarantee (`reverse('lit-download-pdf')` raises `NoReverseMatch`; `/item/<id>/download.pdf` 301-redirects to the canonical page with no `.pdf` in the target). Local Postgres needs `ALTER USER literature CREATEDB;` once so the test runner can spin up `test_literature`.
- **GitHub Actions** runs `pre-commit run --all-files` + `pytest` + `pip-audit` on every PR and on push to `main` (`.github/workflows/ci.yml`). The pytest step boots a `postgres:16-alpine` service container (digest-pinned to match `docker-compose.prod.yml`), sets `DJANGO_SETTINGS_MODULE=literature.settings.ci`, and injects `SECRET_KEY` + `POSTGRES_*` + `SQL_*` env vars directly via the workflow `env:` block — no `.env` file is created. `pip-audit` fails the run when a newer version of a package fixes a known vulnerability (v1.6.9). As a deploy waits for CI, such a package also holds up the next deploy: update it with `uv lock --upgrade-package <name>`, or start the deploy workflow by hand if the deploy cannot wait. Third-party actions (`actions/checkout`, `astral-sh/setup-uv`) are pinned by full commit SHA, bumped weekly by Dependabot (`.github/dependabot.yml` covers the `github-actions`, `docker`, and `uv` ecosystems — the last updates `uv.lock`, which production installs from, in one grouped PR a week, issue #81).
- **Docker compose**: `docker-compose.yml` is for **local development** (volume-mounts the source for hot reload, runs `runserver` against a sidecar Postgres container via `literature.settings.dev`). `docker-compose.prod.yml` is the **production** compose used on Hetzner (bind-mounts `.env` and `data/` dirs, sets `DJANGO_SETTINGS_MODULE=literature.settings.prod`, runs `migrate` + `collectstatic` + `gunicorn`, binds to loopback on offset ports `8002`/`5435`). Both use the same `Dockerfile`. (Compose files land in Phase 7.)
- **pre-commit** is configured (`.pre-commit-config.yaml`) — same hook set as openmv (`pre-commit-hooks` v5, `mypy` v1.13, `isort` 5.13, `black` 24.10, `blacken-docs` 1.19, `flake8` 7.1). Refresh with `pre-commit autoupdate` and re-run `pre-commit run --all-files` before merging.
- **Line length: 120** across the toolchain. `pyproject.toml` carries `[tool.black] line-length = 120` and `[tool.isort] profile = "black" line_length = 120`; `.pre-commit-config.yaml` passes `--line-length 120` to the isort + blacken-docs hooks explicitly (the isort `--profile black` flag otherwise clamps line_length to black's default 88). `.flake8` carries `max-line-length = 120` (Ignores E266/E203/E231/W503).
- **Vendored front-end assets** (`literature/static/literature/vendor/` — MathJax SVG bundle + ECharts, issue #79) are checked in byte-for-byte from `cdn.jsdelivr.net` and pinned by SHA-256 in that dir's `README.md`, which also records a **`Last vendored:` date**. Unlike the Python deps and GitHub Actions, **Dependabot cannot bump these** — there is no automated update path, so they only move when a human/Claude moves them. **Maintenance reminder for Claude:** on any task that already touches this repo, check the `Last vendored:` date — if it's been **roughly 6 months or more**, refresh the bundles to the current stable upstream versions *as part of that same PR* (follow the refresh steps in the vendor `README.md`: re-download, update the version + SHA-256 + `Last vendored:` date, bump `version`/`RELEASES.md`, and note that a browser smoke-check — math renders, sparkline draws, no CSP violations — is the one thing the automated tests can't verify). Don't open a standalone PR just for this; fold it into whatever change is already in flight. If it's clearly under ~6 months, leave them alone. Stay on the MathJax **SVG** bundle (`tex-mml-svg.js`), not CHTML, so no web fonts get pulled at runtime (that would force a `font-src` CSP widening).

## Branch conventions

- Production deploys ship from `main`.
- Revival work happens on `claude/revive-literature-site-*` branches and is reviewed before merge.
- Modernization work after the initial revival happens on `claude/modernize-*` branches.

## Versioning and releases

Every PR that changes runtime behaviour, dependencies, settings, CI, deploy scripts, or public docs **must** bump `version` in `pyproject.toml` and add a matching `## v<new-version>` section to `RELEASES.md` describing the change. The version field is the trigger for the release pipeline — no bump means no release.

Bump heuristic:

- **PATCH** (`x.y.Z`) — bugfixes, dependency security bumps, infra-only tweaks with no user-visible behaviour change.
- **MINOR** (`x.Y.0`) — additive features, schema additions, new templates, new settings modules, CI parity work.
- **MAJOR** (`X.0.0`) — URL or template structure breaks, removal of public views, anything that could surprise an unsuspecting visitor.

If unsure which level to pick, **ask the human reviewer before merging.** When running as Claude Code, ask via `AskUserQuestion` rather than guessing.

Tagging and the GitHub Release are produced automatically by `.github/workflows/release.yml` once the bumped `pyproject.toml` and the matching `RELEASES.md` section land on `main`. The workflow refuses to run if the `## v<version>` heading is missing — that's the safety net. **Do not** create tags manually.

The first release will be `v1.0.0` once Phase 11 lands and the site goes live. Pre-Phase-11 work flows on the `claude/revive-literature-site-*` branch as a single multi-PR effort; no per-PR version bump is required during the revival.

## After opening a PR

Once a PR is posted, watch it. If `main` advances and the PR develops merge conflicts, resolve them on the PR branch and push the merge commit — don't leave the PR sitting in a conflicted state waiting for the human reviewer to rebase. When the conflict is in `pyproject.toml` / `RELEASES.md` because another PR landed a version bump, renumber your section to the next appropriate level on top of the new `main` version (re-apply the PATCH / MINOR / MAJOR heuristic above against the new base) and update any `docs/SECURITY.md` "Fixed in vX.Y.Z" cross-references to match. Re-run `pytest` and `pre-commit` after the merge before pushing.

## Outstanding work

The GitHub issue tracker is the single source of truth for outstanding work: <https://github.com/kgdunn/Django-app-Literature-database/issues>. The original `todo.txt` from 2010 is preserved verbatim at [`docs/legacy-todo.md`](docs/legacy-todo.md) (with each item mapped to a revival phase); don't duplicate the list here — it goes stale.

The revival roadmap (Phases 0–15) is summarized in the **Revival status** table at the top of this file. Each phase is one PR; the plan file at `/root/.claude/plans/we-have-this-code-validated-brooks.md` has the long-form description.

## Keeping this file consistent

CLAUDE.md must stay consistent with the codebase. On any PR that touches `items/`, `tagging/`, `pagehit/`, `pages/`, `kg/`, `literature/`, `pyproject.toml`, `RELEASES.md`, `Makefile`, `.pre-commit-config.yaml`, or `.github/workflows/`, re-read this file before opening the PR and update anything that has drifted — Revival status, Project shape, How it runs, Gotchas, Tooling, Branch conventions, Versioning and releases. If you're Claude Code, run this consistency check on every implementation task, not just when explicitly asked.
