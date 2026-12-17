# Design decisions

One entry per important decision: context, options, choice and reason.

## FastAPI with synchronous endpoints

- **Context:** the challenge allows FastAPI or Flask.
- **Options:** Flask; FastAPI with `async` endpoints; FastAPI with plain `def` endpoints.
- **Choice:** FastAPI with `def` endpoints and a shared `httpx.Client` (one connection pool).
- **Reason:** parameter validation and Swagger docs come for free. FastAPI runs `def` endpoints
  in a thread pool; the work is one external API plus pandas (CPU), so async would add
  complexity without a real gain.

## pandas for cleaning and aggregation

- **Context:** we need numeric cleaning (`"NaN"` strings), sorting, de-duplication and means per
  hour, day or month in a given time zone.
- **Options:** plain Python; pandas.
- **Choice:** pandas.
- **Reason:** a very common package; time-aware resampling does the most delicate part in a few
  lines that are easy to test.

## Station time zone: `Antarctica/Palmer`

- **Context:** daily and monthly aggregation must follow the station's time zone. Both stations
  are in the South Shetland Islands, which use Chilean Antarctic time.
- **Options:** a fixed offset (`-03:00`); the IANA zone `Antarctica/Palmer`.
- **Choice:** `Antarctica/Palmer`.
- **Reason:** today it is UTC-3 all year, but it changed its clock until 2016, and AEMET has data
  since 1990. The IANA zone gets those old days right (23- or 25-hour days); a fixed offset
  would cut them in the wrong place.

## Input dates: Madrid by default, DST traps rejected

- **Context:** `location` (zone or offset) is optional and the spec gives no default. Some Madrid
  times do not exist (March) or happen twice (October).
- **Options:** default Madrid, the station's zone or UTC; for DST traps, guess or reject.
- **Choice:** Madrid by default. An offset inside the date string gives 422 (it goes in
  `location`). A time that does not exist or happens twice gives 422 and asks for an offset.
- **Reason:** the users are in Madrid and read the output in Madrid time. Guessing a DST time
  would silently move the range by one hour.

## Half-open interval [start, end)

- **Context:** AEMET includes both ends of a range (one day returns 145 rows).
- **Options:** closed [start, end]; half-open [start, end).
- **Choice:** half-open.
- **Reason:** consecutive requests (and our monthly chunks) never count the border measurement
  twice; one day is exactly 144 rows.

## Aggregated rows are complete station periods

- **Context:** a Madrid day never matches a station day (00:00 at the station = 04:00 in Madrid in
  winter). Plain resampling gives partial first and last buckets, and the first one is dated
  before the requested start. A partial mean (4 night hours) looks like a full-day mean.
- **Options:** keep partial buckets; extend the range outwards; drop partial buckets; move each
  end to the nearest period boundary.
- **Choice:** move each end to the nearest boundary of the station's hours, days or months
  (forward when exactly in the middle). Put another way, a period is kept when the range covers
  its middle; a range that covers no period's middle gives 422. The response shows the period
  used (`period_start`, `period_end`).
- **Reason:** every row is a complete period, so all means are comparable, and Madrid dates give
  the station days and months with the same dates. Extending outwards would add a whole month
  ("January" in Madrid time touches 31 December at the station); dropping would return nothing
  for a one-day request.
- **Known edge:** "keep a period only when more than half of it is in the range" gives the same
  answer except for a range inside one period: 3 hours around noon at the station give the whole
  day here, 9 hours in the afternoon give 422. Accepted: one rule for every period, the page
  always asks for whole days and months, and `period_start`/`period_end` show what was used.

## Aggregation by mean, gaps not invented

- **Context:** the challenge does not say how to aggregate.
- **Options:** mean, median, last value.
- **Choice:** mean of the valid measurements; a bucket without any valid measurement is dropped.
- **Reason:** the mean is what a business user expects for temperature, pressure and wind speed;
  an empty bucket is a gap, not a value.

## Number of measurements behind each mean

- **Context:** a daily mean can come from 144 measurements or from 3: Gabriel de Castilla sends
  89% of its winter rows as `"NaN"`. A mean alone hides that. The challenge does not ask for it.
- **Options:** nothing; one count per row; one count per data type; a coverage percentage.
- **Choice:** in aggregated rows, one count per selected data type, right after its value
  (`Temperature samples`, `Pressure samples`, `Speed samples`): the valid 10-minute measurements
  behind that mean.
- **Reason:** the data types can have different gaps (in 1990 data, speed has more `"NaN"` than
  temperature), so one number per row would be wrong for some of them. pandas gives the counts
  with the same grouping as the means (`count()` next to `mean()`). Periods are complete, so the
  front-end can turn a count into a percentage (6 per hour, 144 per day).

## Output in Madrid time, always with the offset

- **Context:** the output must be in Europe/Madrid, and the behaviour on DST changes confirmed.
- **Options:** local time without offset; local time with offset.
- **Choice:** every `Datetime` carries its offset (`+01:00` or `+02:00`).
- **Reason:** the repeated hour in October is told apart (`02:00+02:00`, then `02:00+01:00`) and
  the jump in March does not look like a gap in the data.

## Long ranges: monthly chunks in UTC, at most 366 days

- **Context:** AEMET rejects a range longer than one month.
- **Options:** refuse longer ranges, or split them; count the months in the user's zone or in UTC.
- **Choice:** split into calendar months counted in UTC; at most 366 days per request, which means
  at most 13 calls to AEMET.
- **Reason:** AEMET reads the dates in UTC, and a month counted in Madrid time is one hour longer
  in UTC across the October change. The limit protects AEMET and bounds the response time.

## AEMET errors and retries

- **Context:** AEMET reports errors with HTTP 200 and the real code in `estado`; it can also be
  slow, rate-limit us, or send something that is not what it documents.
- **Options:** retry everything; retry only temporary problems.
- **Choice:** retries with exponential backoff only for 429, 5xx and network errors. Envelope 404
  means "no data" (empty list). Our API answers 503 + `Retry-After` when AEMET is down or the
  quota is exceeded, and 502 when our key is rejected or the answer is unreadable (including an
  envelope that is not a JSON object). Data rows that are not JSON objects are dropped and logged.
- **Reason:** retrying only helps with temporary problems. The user can tell "try later" (503)
  from "something is wrong on our side or AEMET's" (502). Envelope 404 is ambiguous (future dates
  and unknown stations both give it), but our station ids are fixed, so it means no data.

## Encoding: UTF-8 first, then ISO-8859-15

- **Context:** AEMET sends the data in ISO-8859-15 and the metadata in UTF-8.
- **Options:** trust the declared encoding; try both.
- **Choice:** decode as UTF-8 and fall back to ISO-8859-15.
- **Reason:** valid UTF-8 with accents is almost never valid by accident, and ISO-8859-15 decodes
  any byte sequence.

## Station name in the output

- **Context:** the challenge maps AEMET's `nombre` to the output field `Station`. AEMET sends an
  internal label ("JCI Estacion meteorologica"); the challenge calls the stations "Meteo Station
  Juan Carlos I" and "Meteo Station Gabriel de Castilla".
- **Options:** copy `nombre` as it comes, or fill `Station` with our name for the requested station.
- **Choice:** our name (`Station.display_name`) in every record; `nombre` is not read.
- **Reason:** business users see the same name they selected, and we do not depend on free text
  from an unreliable source (it could come as "NaN", empty or missing, like the measurements).

## Cache: what is stored and how we know what we have

- **Context:** Part 2. Thousands of requests must not reach AEMET, which updates its data only a
  few times per day and allows one month per call.
- **Options:** cache whole responses (key = request); cache measurements plus a record of what was
  downloaded, by arbitrary intervals, by month or by day.
- **Choice:** clean measurements in `measurements` (key: AEMET station id + UTC instant) and one
  row per downloaded UTC day in `downloaded_days`. A request downloads only its missing or expired
  days, in calls of at most one month: each call takes every day to download up to one month
  after its first one, even with cached days in between. Data is cleaned once, before saving.
- **Reason:** requests overlap (other start, other aggregation), so caching responses would
  download the same data again and again. Days give precise freshness without interval
  arithmetic. A downloaded day without rows is remembered too, so a gap at AEMET is not asked
  again on every request (only once it expires: see the next decision). Calls by month window
  (found in a review): grouping only consecutive days would make one call per gap, so days
  spread over a range (incomplete days, for example) could cost dozens of calls; now a request
  costs at most one call per month (13 for 366 days), at the price of downloading some cached
  days again.

## Cache freshness

- **Context:** AEMET adds or corrects recent data a few times per day; old data does not change.
  But it can also publish very late: in December 2026 it had no Antarctic data after 13 March
  2026 (checked with real calls), so "3 days old" does not mean "complete".
- **Options:** one expiry time for everything; never expire; treat final and recent days apart;
  final only when old enough and complete.
- **Choice:** a day is final, never downloaded again, when it was downloaded once it was 3 days
  old and it has all its 144 measurements. Any other day expires after 3 hours: recent days, and
  old days that are empty or incomplete. Both times are settings (`CACHE_SETTLE_DAYS`,
  `CACHE_TTL_MINUTES`). Days that have not started yet are never requested.
- **Reason:** old data is most of what users ask for, and after one download it costs AEMET
  nothing. Recent data is at most 3 hours behind AEMET, and so is data AEMET publishes months
  late: a gap is never frozen in the cache. Cost: an incomplete day is asked again at most every
  3 hours, and only when someone requests it. The count comes from the stored measurements
  (rows with "NaN" values count: the row exists), so the schema did not change.

## High availability when AEMET fails

- **Context:** high availability during business hours; AEMET can be down or out of quota.
- **Options:** fail (503) whenever a refresh fails; serve what the cache has.
- **Choice:** if every day of a failed call is in the cache, even expired, we serve it and log a
  warning. Only data never downloaded gives 503 or 502. `/health/ready` checks the database and
  not AEMET.
- **Reason:** data a few hours old is much better than an error for a trader. Readiness tells
  whether we can answer, and we can while the cache works, even with AEMET down.

## Concurrent requests for the same data

- **Context:** FastAPI runs `def` endpoints in a thread pool; many users may ask for the same new
  data at the same moment.
- **Options:** no coordination (every request calls AEMET); one lock per station; one per day.
- **Choice:** one lock per station in the process. A request checks the cache without the lock;
  only if it must download does it take the lock and check again, because another request may
  have downloaded the days while it waited.
- **Reason:** simple and enough for one process: cached reads never wait, and missing data is
  downloaded once. Limitation: with several processes or servers the lock is not shared; that
  needs a shared database (for example PostgreSQL with advisory locks) or one background downloader.

## SQLite practices

- **Context:** the challenge asks for SQLite with good database practices.
- **Options:** an ORM (SQLAlchemy); the standard `sqlite3` module.
- **Choice:** `sqlite3`, with: WAL mode; a 5-second busy timeout; `synchronous=NORMAL`; one short
  connection per operation plus one idle connection kept open; parameterised queries; upserts; one
  transaction per download; schema created at start-up; no extra index; UTC times as fixed text.
- **Reason:** no dependency for a handful of simple queries. WAL lets readers and the writer work
  at the same time. Per-operation connections are safe with FastAPI's thread pool. The idle
  connection stops SQLite from rewriting and deleting the WAL after every operation (measured:
  ~180 ms down to ~30 ms per operation on a slow disk). Upserts make a second download safe; one
  transaction keeps measurements and downloaded days consistent. The primary keys
  (station + time, station + day) are exactly what every query filters on, so no other index helps.

## Front-end stack

- **Context:** Part 3 asks for a table and, if possible, a chart; they value TypeScript and code
  organisation. The users are not technical.
- **Options:** server-rendered pages (Jinja); React, Vue or Svelte with Vite; chart libraries
  Recharts, Chart.js, ECharts.
- **Choice:** Vite + React + TypeScript and Recharts. Nothing else: no router, no state library,
  no UI kit, no CSS framework. Logic lives in pure functions (`query.ts`, `format.ts`,
  `chartData.ts`) tested with Vitest; components only draw.
- **Reason:** React and TypeScript are the most common choice, so the next developer knows them.
  Recharts is plain React components and covers line charts with tooltips. One page with one form
  needs no router or state library.

## The form follows the aggregation

- **Context:** the API takes start and end as date-times with the end not included. Business
  users think "from 1 to 15 January" and expect the 15th to be included.
- **Options:** always ask for two date-times; change the inputs with the aggregation.
- **Choice:** date-times (end not included) for raw and hourly; days for daily and months for
  monthly, both ends included. The front-end turns them into the API's date-times. Dates are read
  in Madrid time unless the user picks another zone; results are always in Madrid time.
- **Reason:** each user picks what they think in, and every label says what is included. The API
  keeps one simple rule; the translation is one tested function (`buildParams`).

## Charts and table

- **Context:** temperature, pressure and wind speed have different units and scales; a year of
  10-minute data is 52,000 rows; some periods have few or no measurements.
- **Options:** one chart with two y axes; one chart per data type; plot every point.
- **Choice:** one small chart per data type, each with its own axis and fixed colour; gaps in the
  data break the line; above 2,000 points the chart keeps one in every N and says so. The table
  shows the first 500 rows and a "data coverage" column (⚠ below 50%); CSV download has every row.
- **Reason:** two y axes invite false comparisons. A line across a gap would invent data. A mean
  from 13% of the day looks as trustworthy as a full one unless we say so. Thousands of table rows
  make the page slow, and traders who want every row want them in a spreadsheet anyway.

## Times shown as the API sends them

- **Context:** the browser converts dates to the user's own time zone when it parses them.
- **Options:** parse with `Date` and format with `Intl`; rewrite the API's text.
- **Choice:** the front-end shows the API's Madrid text ("15 Jan 2024 04:10 CET"), naming the
  offset; it only parses dates to place points on the chart's time axis.
- **Reason:** a trader in London sees the same times as one in Madrid and as the CSV. The repeated
  hour in October stays readable (CEST, then CET).

## Error messages for business users

- **Context:** the API answers 422 (with a clear sentence or a FastAPI list), 502 and 503.
- **Choice:** the front-end shows our own 422 and 503 sentences as they are, replaces FastAPI's
  technical lists and every 502 with plain words, and checks the form before calling. A failed
  `fetch` (server down, no network) gets its own message.
- **Reason:** "AEMET rejected the API key" means nothing to a trader and leaks internals; "the end
  must be after the start" is better said before a request.

## The page opens on the newest data

- **Context:** in December 2026 AEMET had no Antarctic data after 13 March 2026, so a page that
  opens on "the last 30 days" showed nothing to a first-time user. AEMET has no call that says
  where the data ends.
- **Options:** a fixed default range written in the code; keep "the last 30 days" and explain the
  empty result; a `latest` endpoint that finds the newest data.
- **Choice:** `GET /api/v1/stations/{station}/latest` looks back one UTC calendar month at a time
  (one AEMET call each, at most 24) through the cache and returns the newest measurement with a
  valid value. The page asks for it when it opens and when the station changes, starts the form
  on the 30 days up to that day, loads them at once, and says when the newest data is.
- **Reason:** a fixed range is stale as soon as AEMET publishes again; an explanation still
  shows an empty page. Going through the cache makes the search cheap after the first time
  (1.2 s with real AEMET, then 0.01 s), keeps the downloaded months for the queries that
  follow, and asks again for empty months only when they expire (3 hours).
- **Availability (found in a review):** if AEMET fails during the search, it stops calling
  AEMET and returns the newest data already cached (503 only when there is none), so the page
  does not open on an empty range just because AEMET is down. The page waits for the answer
  15 seconds at most (a slow AEMET could otherwise hide the form for up to nginx's 120 s); the
  server finishes the search anyway, so the cache is ready for the next visit.

## CORS

- **Context:** the front-end runs on another origin (port 5173 in development), so the browser
  blocks it from reading API answers unless the API allows it.
- **Options:** allow every origin (`*`); a list in the settings; serve both from one origin.
- **Choice:** FastAPI's `CORSMiddleware` with `CORS_ORIGINS` from the settings (default: the Vite
  dev server), GET only.
- **Reason:** a closed list is the safe default and changes per environment without code. One
  origin behind a reverse proxy would remove CORS; that belongs to the deployment (step 8).

## Continuous integration with GitHub Actions

- **Context:** the checks must run on every change, on a clean machine, not only on mine.
- **Options:** run them by hand; GitHub Actions; another CI service (GitLab CI, Jenkins).
- **Choice:** one workflow, three jobs: `backend` (ruff and pytest on Python 3.11 and 3.12),
  `frontend` (Vitest, type check, build) and `docker` (start Compose and call the page and the
  API through nginx), the last one only when the first two pass. Read-only token, no secrets,
  pip and npm caches, a time limit per job.
- **Reason:** the repository lives on GitHub. No secret is needed because no test calls AEMET.
  The Docker job catches what unit tests cannot see: a broken Dockerfile or wrong wiring.
  Limitation: Python dependencies only have lower bounds, so CI and the image install the newest
  versions; a lock file (pip-tools or uv) would make builds repeatable. The front-end is locked.

## Docker: two images, nginx in front

- **Context:** start the backend and the front-end with one command.
- **Options:** the Vite development server in a container; FastAPI also serving the built page;
  nginx serving the page and forwarding API calls.
- **Choice:** service `api` (Python slim image, uvicorn) and service `web` (multi-stage build:
  Node builds the page, then only nginx and the built files). nginx forwards `/api` and `/health`
  to `api`. Page on port 8080; the API also on 8000 for curl and Swagger.
- **Reason:** close to production: a web server serves static files and Node is not in the final
  image. The browser sees one origin, so CORS is not used in Docker. Each part keeps its image.

## nginx asks Docker's DNS again for the API address

- **Context:** found while testing Compose. nginx resolves `api` once, at start-up. When Compose
  recreated the API container with a new address, nginx kept sending API calls to the old one,
  which another container had taken (it answered our requests with its own 404).
- **Choice:** `resolver 127.0.0.11 valid=10s` (Docker's DNS) and the address in a variable, so
  nginx resolves it again at most every 10 seconds.
- **Reason:** reproduced, fixed and checked again with the same experiment. Without it, a deploy
  that only recreates the API can send traffic to the wrong place until nginx restarts.

## Secrets and settings in containers

- **Context:** the AEMET key must never be in an image or in the repository.
- **Choice:** `compose.yaml` takes `AEMET_API_KEY` from the shell or from a `.env` file next to
  it, stops with a clear message when it is missing, and gives it to the container when it starts.
  `.dockerignore` keeps `.env` out of the build; the API runs as a normal user; `DATABASE_PATH`
  is fixed in the image to the volume.
- **Reason:** an environment variable is what the challenge asks, and the image can be shared.
  Limitation: anyone who can use Docker on the host can read it (`docker inspect`); Docker
  secrets or a secret manager would be the next step.

## SQLite on a named volume, one API process

- **Context:** the cache must survive restarts and new images; the download lock lives in memory.
- **Choice:** a named volume `cache` mounted at `/data`; one uvicorn process (its thread pool
  serves concurrent requests); health check on `/health/ready`; `web` starts when `api` is
  healthy; both restart unless stopped by hand.
- **Reason:** Docker manages the volume (no host folder permissions; SQLite's WAL needs a local
  disk, not a network share). Several processes would still give correct data (upserts) but could
  download the same days twice. Scaling out needs a shared database (see the concurrency entry).

## Step-by-step code review stopped from step 7

- **Context:** my brief for Claude Code ([`CLAUDE.md`](../CLAUDE.md)) asks it to stop at the end
  of each step until I review it. I did that up to step 6 (Part 1 and the SQLite cache). The
  deadline was about one week.
- **Options:** keep reviewing the code of every step before the next one; stop that review to
  finish in time.
- **Choice:** from step 7 on (the front-end, commit `bab9dc3`, and every commit after it), I
  stopped reviewing the code step by step, to finish quickly.
- **Reason:** lack of time. That code was still checked by the tests, ruff, the type check, the
  CI on every push, manual checks against the real AEMET API and a code review by Claude Code at
  the end (its fixes are the last two `fix:` commits).
