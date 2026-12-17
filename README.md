# AEMET Antarctica weather data

A small, near-production app that retrieves, stores and shows the weather measurements of
the two Spanish Antarctic stations, **Juan Carlos I** and **Gabriel de Castilla**, from
AEMET OpenData. It is meant for the Business Development and Trading teams, to study a
possible wind energy project.

- **Part 1, web API:** `GET /api/v1/measurements` (FastAPI) returns clean measurements,
  raw or as hourly, daily or monthly means, always in Madrid time with its offset.
- **Part 2, cache:** SQLite keeps what AEMET already sent. AEMET is only called for missing
  or recent days, and cached data is still served when AEMET is down.
- **Part 3, web page:** React + TypeScript: a form, one chart per data type, a table and a
  CSV download, written for non-technical users.

Everything starts with one command (Docker Compose), and GitHub Actions checks every change.

![The page with real AEMET data: daily means at Juan Carlos I, 12 February to 13 March 2026](docs/screenshot.png)

*The page as it opens, with real AEMET data (17 December 2026): the 30 days up to the newest
data AEMET had published.*

## Contents

1. [Quick start](#quick-start)
2. [Using the API](#using-the-api)
3. [Architecture](#architecture)
4. [Time zones and daylight saving time](#time-zones-and-daylight-saving-time)
5. [Source issues and how I handle them](#source-issues-and-how-i-handle-them)
6. [Cache and availability](#cache-and-availability)
7. [The web page](#the-web-page)
8. [Configuration](#configuration)
9. [Tests and continuous integration](#tests-and-continuous-integration)
10. [Main decisions](#main-decisions)
11. [Assumptions and limitations](#assumptions-and-limitations)
12. [Improvements for a long-term version](#improvements-for-a-long-term-version)
13. [How I worked with AI](#how-i-worked-with-ai)
14. [Project structure](#project-structure)

## Quick start

You need an AEMET OpenData key (free):
https://opendata.aemet.es/centrodedescargas/altaUsuario

### With Docker (recommended)

Requirements: Docker with Compose v2.

```bash
export AEMET_API_KEY=your-key      # or write AEMET_API_KEY=... in a .env file in this folder
docker compose up --build
```

- Web page: http://localhost:8080. It opens on the 30 days up to the newest data AEMET has
  published and shows them (on 17 December 2026, AEMET had nothing after 13 March 2026). The
  first time, finding that date takes a few seconds.
- API and its interactive docs (Swagger): http://localhost:8000/docs

The page's nginx forwards `/api` to the API, so the browser talks to one address. The cache
lives in the Docker volume `cache`: `docker compose down` keeps it, `docker compose down
--volumes` deletes it. Logs: `docker compose logs -f api`. The key is given to the container
when it starts and is never stored in an image; note that `docker compose config` prints it.

### Without Docker

Backend (Python 3.11 or newer):

```bash
cd backend
python -m venv .venv
source .venv/bin/activate          # Windows: .venv\Scripts\activate
pip install -e ".[dev]"
cp ../.env.example .env            # then write your AEMET key in .env
uvicorn aemet_api.main:create_app --factory --reload
```

The API runs on http://localhost:8000; the SQLite cache file (`aemet_cache.sqlite3` by
default) is created at start-up.

Front-end (Node.js 22.12 or newer), with the backend running:

```bash
cd frontend
npm install
npm run dev                        # http://localhost:5173
```

The page calls the API at `http://localhost:8000` (`VITE_API_URL` in `frontend/.env` to
change it). The API only answers browsers coming from the origins in `CORS_ORIGINS`
(default: `http://localhost:5173`).

## Using the API

`GET /api/v1/measurements`

| Parameter | Required | Values | Default |
|---|---|---|---|
| `station` | yes | `juan_carlos_i` (Meteo Station Juan Carlos I) or `gabriel_de_castilla` (Meteo Station Gabriel de Castilla) | |
| `start` | yes | `AAAA-MM-DDTHH:MM:SS`, without offset | |
| `end` | yes | `AAAA-MM-DDTHH:MM:SS`, without offset; **not included** | |
| `location` | no | time zone of `start` and `end`: a location (`Europe/Berlin`) or an offset (`+02:00`) | `Europe/Madrid` |
| `aggregation` | no | `none`, `hourly`, `daily`, `monthly` | `none` |
| `data_types` | no, repeatable | `temperature`, `pressure`, `speed` | all three |

```bash
# Raw 10-minute data for one day, dates read in Madrid time
curl "http://localhost:8000/api/v1/measurements?station=juan_carlos_i&start=2024-01-15T00:00:00&end=2024-01-16T00:00:00"

# Daily mean wind speed for an austral winter, dates given as UTC-3 (the station's time)
curl "http://localhost:8000/api/v1/measurements?station=gabriel_de_castilla&start=2024-06-01T00:00:00&end=2024-09-01T00:00:00&location=-03:00&aggregation=daily&data_types=speed"
```

Answer of `station=juan_carlos_i&start=2024-01-15T00:00:00&end=2024-01-16T00:00:00&aggregation=daily`
(the shape is real; the numbers are only an illustration):

```json
{
  "station": "Meteo Station Juan Carlos I",
  "aggregation": "daily",
  "timezone": "Europe/Madrid",
  "period_start": "2024-01-15T04:00:00+01:00",
  "period_end": "2024-01-16T04:00:00+01:00",
  "count": 1,
  "data": [
    {
      "Station": "Meteo Station Juan Carlos I",
      "Datetime": "2024-01-15T04:00:00+01:00",
      "Temperature (ºC)": 1.52,
      "Temperature samples": 144,
      "Pressure (hpa)": 989.41,
      "Pressure samples": 144,
      "Speed (m/s)": 6.83,
      "Speed samples": 143
    }
  ]
}
```

- The output fields are the ones the challenge asks for: `Station`, `Datetime`,
  `Temperature (ºC)`, `Pressure (hpa)`, `Speed (m/s)`. A value is `null` when there is no
  valid measurement.
- `Datetime` is always in Madrid time with its offset. In aggregated rows it is the start of
  the hour, day or month.
- Aggregated rows are means and add `<Type> samples`: how many valid 10-minute measurements
  are behind each mean (144 is a complete day). Rows are always complete station periods:
  `period_start` and `period_end` say exactly what was covered (see the next sections).

| Status | When |
|---|---|
| `422` | Invalid parameters, with a sentence that says what to fix: end not after start, range longer than 366 days, unknown time zone, a time that does not exist or happens twice because of DST, an offset written inside the date, a range too short for the aggregation, a value outside the lists |
| `502` | AEMET rejected our key or sent something we cannot read (details in the logs, not in the answer) |
| `503` | AEMET is down or out of quota and the cache does not have the data; header `Retry-After: 60` |

Where a station's published data ends, since AEMET can be months late:

```bash
curl "http://localhost:8000/api/v1/stations/juan_carlos_i/latest"
# {"station":"Meteo Station Juan Carlos I","latest":"2026-03-13T20:50:00+01:00"}
```

`latest` is the newest measurement with a valid value, in Madrid time, or `null` if there is
none in the last 24 months. AEMET has no call for this, so the API looks back one UTC month
at a time through the cache: the first answer took 1.2 s with real AEMET (ten months without
data), the next ones 0.01 s. If AEMET fails, it stops calling it and answers with the newest
data already in the cache; only when the cache has none does it give the `502`/`503` errors
above.

Other endpoints: `/health` (the process answers), `/health/ready` (the cache database
answers), `/docs` (Swagger).

## Architecture

```
Browser ──> web (nginx: page files) ──/api──> api (FastAPI + uvicorn) ──> AEMET OpenData
                                                    │
                                                    └── SQLite cache (Docker volume)

Inside the API, each layer only uses the ones below it:

  api.py ............... HTTP: parameters, validation, error codes
    │
  service.py ........... use case: which days are missing -> download -> save -> read -> build
    ├── aemet/client.py ... AEMET: two-step download, retries, `estado` codes, encodings
    ├── store.py .......... SQLite: measurements and downloaded days
    └── processing.py ..... pure functions: clean, filter, aggregate, format
```

What happens on a request:

1. `api.py` reads `start` and `end` in the user's time zone (`timezones.py`), rejects
   impossible or ambiguous times, checks the range and moves it to complete station periods.
2. `service.py` lists the UTC days the range needs. Days that are missing from the cache, or
   expired, are downloaded from AEMET (in calls of at most one month, never more calls than
   months asked, one download at a time per station), cleaned and saved.
3. The range is read from SQLite, and `processing.py` keeps [start, end), aggregates on the
   station's calendar and writes Madrid times.

Rules that keep it easy to test and to change:

- `api.py` has no business logic; `processing.py` does no input or output, so it is tested
  with plain data.
- The service depends on an interface (`MeasurementSource`), not on the AEMET client: tests
  give it a fake source, and another data provider would plug in the same way.
- All the time zone rules live in two files: `timezones.py` (input) and `processing.py`
  (station calendar and Madrid output).
- Adding a station is one entry in `stations.py` (AEMET id, name, time zone).

## Time zones and daylight saving time

Three clocks meet here: the user's, the station's and Madrid's.

**Input.** `start` and `end` are wall-clock times in `location` (Madrid by default). A time
that does not exist (Madrid, 31 March 2024, 02:30: clocks jump from 02:00 to 03:00) or that
happens twice (27 October 2024, 02:30: clocks go back from 03:00 to 02:00) is rejected with
`422` instead of guessed. An offset is never ambiguous, so the message asks for one:
`location=+02:00`.

**Station.** Both stations are in the South Shetland Islands, on Chilean Antarctic time. The
code uses the IANA zone `Antarctica/Palmer`: UTC-3 all year since 2016, with DST before.
That matters because AEMET has data since 1990: some old station days had 23 or 25 hours,
and on some the clock skipped midnight. Today a station day starts at 03:00 UTC, which is
04:00 in Madrid in winter and 05:00 in summer.

- Daily and monthly means follow the station's calendar, as the challenge asks.
- Hourly means use UTC hours: Madrid and the station have whole-hour offsets, so an hour
  starts at the same instant for both.
- Aggregated rows are always complete periods. Each end of the range moves to the nearest
  hour, day or month boundary of the station (forward when exactly in the middle), and the
  answer says which period was used (`period_start`, `period_end`). For example, Madrid
  dates 15–16 January become station days 15–16 January (`period_start` 04:00 Madrid). Put
  another way, a period is kept when the range covers its middle. When both ends move to the
  same boundary, the range covers no period's middle and the answer is `422`. This matters
  only for a range inside one period: 3 hours around noon at the station give that whole day,
  9 hours in the afternoon give `422`. The page always asks for whole days and months.
  Without this, the first and last rows would be means of a few hours, side by side with
  full days.

**Output.** Every `Datetime` is Madrid time with its offset, so DST changes stay readable:

| Madrid change | 10-minute rows around it |
|---|---|
| Spring, 31 March 2024 | `01:50:00+01:00`, then `03:00:00+02:00`: 10 minutes apart, no false gap |
| Autumn, 27 October 2024 (hourly means) | `02:00:00+02:00`, then `02:00:00+01:00`: the repeated hour, told apart by the offset |

All of the above is covered by tests in `test_timezones.py`, `test_processing.py` and
`test_api.py`.

## Source issues and how I handle them

The interviewer warned that the AEMET API has "bugs on purpose". These were seen with real
calls (16 and 17 December 2026); each one is handled in the code and covered by a test.

| What AEMET does | How it is handled | Tests |
|---|---|---|
| **Answers in two steps**: an envelope with a `datos` URL (signed, it expires), then the data at that URL | The client does both steps in one call and never stores the URL | `test_two_step_flow_returns_rows_and_sends_key` |
| **Errors come with HTTP 200**: the real code is the `estado` field | `estado` is read on every answer: 404 = no data, 401 = bad key (`502`), 429 = quota (`503`), 400 = our bug, logged as an error (`502`), anything else = `502` | `test_envelope_400_is_a_response_error`, `test_envelope_429_means_unavailable`, `test_unexpected_envelope_raises_response_error` |
| **One month at most per call** (`estado` 400) | Ranges are split into calendar months in UTC: at most 13 calls for the 366-day limit, and only for days the cache lacks; days to download that are spread over a month share one call | `test_long_range_is_split_by_month`, `test_months_are_counted_in_utc`, `test_download_ranges_take_up_to_one_month_per_call`, `test_scattered_days_never_multiply_the_calls` |
| **End before start, or a date without the `UTC` suffix** (`estado` 400, with a badly written message) | Our API checks the range first (`422` with a clear message); dates always go to AEMET in UTC as `AAAA-MM-DDTHH:MM:SSUTC` | `test_invalid_parameters_give_422_with_a_clear_message`, `test_dates_are_sent_to_aemet_in_utc` |
| **"No data" is ambiguous**: a future date and a station that does not exist both give `estado` 404 | Only the two valid station ids can be sent, and days that have not started are never requested, so a 404 can only mean "no data": an empty result | `test_no_data_returns_empty_list`, `test_days_that_have_not_started_are_not_requested`, `test_values_outside_the_allowed_lists_give_422` |
| **`fhora` is in UTC** (`2024-01-15T00:10:00Z`), every 10 minutes. Checked: at Juan Carlos I the solar radiation curve (`radWM2`) is centred at 16:08 in `fhora`, and solar noon there is about 16:10 UTC | Read as UTC, stored in UTC, written in Madrid time with the offset | `test_returns_measurements_in_madrid_time` |
| **Months without data**: on 17 December 2026 there was nothing after 13 March 2026 19:50 UTC, for either station; every later range gives `estado` 404 | A downloaded day is final only when it has all 144 measurements; an empty or incomplete day is asked again after 3 hours, so data that AEMET publishes late is picked up, never frozen as a gap. `GET /api/v1/stations/{station}/latest` finds where the data ends, and the page opens there instead of on an empty "last 30 days" | `test_a_day_aemet_publishes_late_is_not_frozen`, `test_cache_policy`, `test_latest_measurement_looks_back_one_month_at_a_time`, `test_latest_gives_the_newest_data_in_madrid_time` |
| **Missing values are the string `"NaN"`**, not `null` | Converted to real missing values: `null` in the output, left out of means and counts | `test_nan_strings_become_null`, `test_samples_count_only_valid_measurements` |
| **Rows sometimes come out of order** | Sorted by time; a repeated timestamp keeps the last row | `test_rows_out_of_order_are_sorted_and_duplicates_removed` |
| **The range includes both ends**: one day returns 145 rows (144 + 1) | Everything works on [start, end): the end is not included, so the border row is not counted twice, also between monthly chunks | `test_range_is_half_open`, `test_chunk_borders_are_not_counted_twice` |
| **Fields differ between stations** (Gabriel de Castilla has no `altNieve`, `radKjM2`, `rec`, `tsb`) | Only `temp`, `pres` and `vel` are used (both stations have them); a missing field becomes `null` instead of an error | `test_missing_sensor_field_gives_null` |
| **Inconsistent encoding**: data in ISO-8859-15, metadata in UTF-8 | Every answer is decoded as UTF-8 first, then as ISO-8859-15 | `test_utf8_responses_are_also_decoded` |
| **The metadata does not match the data** (documents `fecha` and `hora` but the data has `fhora`; `ddd` documented as integer but has decimals; typo "Identificacivo") | The code relies on the fields seen in real data, not on the metadata | |
| **Gabriel de Castilla in the austral winter**: 89% of the rows of July 2024 are `"NaN"`; the station is almost off, but the rows exist | Means use valid measurements only; each aggregated row says how many were behind it (`<Type> samples`); periods without any valid value are left out, never invented; the page shows the coverage and flags means based on less than half of the expected measurements | `test_data_type_without_valid_values_is_null_with_zero_samples`, `test_hour_without_data_is_not_invented`, `format.test.ts` |
| **Station ids and names**: Juan Carlos I = `89064` ("JCI Estacion meteorologica"), Gabriel de Castilla = `89070` ("GdC Estacion meteorologica"); `qdato` is always 0.0 | The API takes readable values (`juan_carlos_i`) and writes the business names the challenge asks for, not AEMET's labels; `qdato` is ignored | `test_station_name_does_not_depend_on_aemet_nombre` |

The source is unreliable on purpose, so the code also guards against problems that were not
seen but are cheap to handle: HTTP 429, 5xx and network errors are retried with exponential
backoff (a 401 is not retried); invalid JSON, an envelope or a data answer with the wrong
shape, rows that are not JSON objects and unreadable timestamps are dropped or turned into
`502`, never into a crash (`test_aemet_client.py`, `test_processing.py`).

## Cache and availability

The traders will send thousands of requests, AEMET updates its data only a few times a day,
and the app must keep working during business hours.

- **What is stored:** the clean 10-minute measurements, by station and UTC instant, plus which
  UTC days were downloaded and when. Each request downloads only the days the cache lacks or
  that have expired, so a range that overlaps an earlier one only costs the new days. Days to
  download within one month share one call, even with cached days between them, so a request
  never makes more AEMET calls than the months it covers (13 at most).
- **Freshness:** a day downloaded when it was already 3 days old, with all its 144
  measurements, is final and is never downloaded again. Any other day expires after 3 hours:
  recent days, and old days that are empty or incomplete, because AEMET can publish months
  late (both times are settings). Days that have not started are never requested.
- **AEMET down:** if the cache has the days, even expired, they are served and a warning is
  logged. Only data never downloaded gives `503`. The search for the newest data also falls
  back to the cache. `/health/ready` checks the database, not AEMET, on purpose: the app can
  still answer.
- **Many requests at once:** one lock per station. A request reads the cache without waiting;
  only a request that must download takes the lock, and it checks the cache again, because
  another request may have just downloaded the same days.
- **SQLite practices:** the standard `sqlite3` module, WAL mode (readers do not block the
  writer), a 5-second busy timeout, `synchronous=NORMAL`, parameterised queries, upserts, one
  transaction per download, the schema created at start-up, and one idle connection kept open
  so SQLite does not rewrite its WAL file after every operation (measured: from ~180 ms to
  ~30 ms per operation on a slow disk).
- **Logging:** every AEMET call with its row count and time, cache hits and misses, retries,
  errors and stale answers. The key is never logged (a `SecretStr`, sent in a header, not in
  the URL).

## The web page

For users who are not technical, the page:

- opens on the 30 days up to the newest data AEMET has published for the station and shows
  them at once, and says under the form when that newest data is (for the selected station).
  It waits 15 seconds at most for that date; after that it opens on the last 30 days;
- changes its date inputs with the aggregation: date-times (end not included) for raw and
  hourly values, whole days for daily means and whole months for monthly means, both ends
  included;
- reads dates in Madrid time unless the user picks another time zone, and always shows
  results in Madrid time (with CET or CEST), whatever the browser's own time zone;
- draws one small chart per data type, each with its own axis (no dual axes), with gaps in
  the data shown as breaks in the line, and a tooltip with the exact time and value;
- shows a table with the share of measurements behind each mean (⚠ below 50%), and downloads
  every row as CSV;
- explains errors in plain words (for example, it never shows "AEMET rejected the API key"),
  keeps the previous results visible while loading, works on phones and in dark mode.

The logic (form to API parameters, formatting, chart data) is in pure TypeScript functions
with tests; the React components only draw.

## Configuration

Environment variables of the API (or a `backend/.env` file):

| Variable | Default | Meaning |
|---|---|---|
| `AEMET_API_KEY` | (required) | AEMET OpenData key |
| `AEMET_BASE_URL` | `https://opendata.aemet.es/opendata` | AEMET address |
| `AEMET_TIMEOUT_SECONDS` | `30` | Time limit of one AEMET call |
| `AEMET_MAX_RETRIES` | `3` | Attempts for temporary errors |
| `AEMET_BACKOFF_SECONDS` | `1.0` | First wait between attempts (then doubled) |
| `MAX_RANGE_DAYS` | `366` | Longest range of one request |
| `DATABASE_PATH` | `aemet_cache.sqlite3` | SQLite file (`/data/...` in Docker) |
| `CACHE_TTL_MINUTES` | `180` | When a recent or incomplete day expires |
| `CACHE_SETTLE_DAYS` | `3` | When a complete day is final |
| `CORS_ORIGINS` | `["http://localhost:5173"]` | Web pages allowed to call the API from a browser |
| `LOG_LEVEL` | `INFO` | Logging level |

The page reads `VITE_API_URL` when it is built (default `http://localhost:8000`; empty in
Docker, where nginx forwards `/api`).

## Tests and continuous integration

```bash
cd backend && pytest && ruff check . && ruff format --check .    # 130 tests
cd frontend && npm test && npm run build                         # 48 tests, type check, build
```

No test calls the real AEMET API. The AEMET client is tested with a fake HTTP transport, the
service with a fake data source and the cache with a temporary SQLite file; one test runs the
whole API against a fake AEMET server. On disks where `fsync` is slow (some WSL setups), keep
the temporary files in memory: `pytest --basetemp=/dev/shm/aemet-tests`.

GitHub Actions (`.github/workflows/ci.yml`) runs on every push to `main` and every pull
request:

| Job | What it checks |
|---|---|
| `backend` | `ruff check`, `ruff format --check` and `pytest`, on Python 3.11 and 3.12 |
| `frontend` | `npm ci`, Vitest, type check and production build |
| `docker` | after the two above: builds the images, starts Compose and calls the page and the API through nginx |

No job needs the AEMET key.

## Main decisions

Each one, with its context, options and reason, is in
[`docs/DECISIONS.md`](docs/DECISIONS.md).

- FastAPI with plain `def` endpoints and one shared HTTP connection pool; pandas for cleaning
  and aggregation.
- Input dates in Madrid time by default; DST gaps and overlaps rejected, not guessed.
- Half-open ranges [start, end); aggregated rows are complete station periods.
- Means use valid measurements only, with their count; gaps are never filled.
- Station time zone `Antarctica/Palmer` (correct back to 1990, not only today).
- Long ranges split into calendar months in UTC; at most 366 days per request.
- Retries only for temporary errors; AEMET errors become `502` or `503` for our users.
- Cache by UTC day: a complete day is final after 3 days, anything else expires after 3
  hours; stale data rather than an error when AEMET is down.
- AEMET can be months late, so the API finds where the data ends (looking back one month at a
  time through the cache) and the page opens there, already showing the data.
- SQLite with the standard library and WAL; one lock per station.
- React + TypeScript + Recharts, no other libraries; logic in tested pure functions.
- Two Docker images with nginx in front (one origin for the browser), the cache on a named
  volume, the key only at run time.

## Assumptions and limitations

Checked with real data (17 December 2026):

- `fhora` is truly UTC: the solar radiation curve is centred on solar noon in UTC (see
  [Source issues](#source-issues-and-how-i-handle-them)).
- Every row carries the id of the station that was asked for (`identificacion`, seen in 1990
  and 2024 for Juan Carlos I and in 2024 for Gabriel de Castilla), so rows are not filtered.
- AEMET does **not** always complete a day within 3 days: it had no data after 13 March
  2026. The cache was changed for this (an incomplete day is never final).

Still assumed:

- A complete day has 144 measurements (one every 10 minutes, as in every day seen). A day
  with a missing timestamp would never become final: it would cost one AEMET call every
  3 hours while someone asks for it, but the data would stay correct.

Known limitations:

- **One API process.** The download lock lives in memory and SQLite lives on one machine.
  Several processes would still give correct data (upserts) but could download the same days
  twice; several servers need a shared database.
- **Large answers.** A year of raw data is about 52,000 rows in one JSON answer: no
  pagination or streaming. The page shows the first 500 rows (the CSV has all) and thins
  charts above 2,000 points.
- **No authentication or rate limiting** on our API.
- **Python dependencies are not locked** (only lower bounds), so a new release of a package
  could break a build; the front-end is locked.
- **The key is an environment variable**, readable by anyone who can use Docker on the host.
- **No browser end-to-end tests**: the page's logic is tested, its rendering was checked by
  hand.

## Improvements for a long-term version

For the wind energy study:

- **Wind at hub height.** The stations measure wind close to the ground (meteorological
  stations usually measure at 10 m; the height of these sensors should be confirmed with
  AEMET), while turbine hubs are many tens of metres higher. Wind grows with height, so the
  data needs a shear model (power or log law with the site's roughness), ideally checked
  with a measurement mast or a lidar.
- **Energy needs the distribution, not the mean.** Turbine power grows with the cube of the
  wind speed (up to the turbine's rated speed), so energy computed from a mean speed is usually
  too low. The 10-minute data must be kept (the cache already does) and used with a turbine
  power curve, or summarised as a distribution (histogram, Weibull fit) instead of means.
- **Air density.** Cold air is denser and gives more power at the same speed. Temperature and
  pressure, which the app already returns, give the density (ρ = p / (R·T)).
- **Winter gaps.** Gabriel de Castilla is almost off in the austral winter, so it cannot
  describe a whole year alone. Juan Carlos I, reanalysis data (for example ERA5) and a
  long-term correction (measure-correlate-predict) would fill the gaps.
- **More variables:** wind direction (`ddd`) for wind roses and turbine layout, and other
  fields AEMET already sends.

For the platform:

- A shared database (for example PostgreSQL) so several API instances can run, with the
  download lock in the database or one background downloader; a scheduled refresh of recent
  days before business hours, so users never wait for AEMET.
- Pagination or streaming for large answers; compression in the API itself when it is not
  behind nginx.
- Company login and rate limits per user; the key in a secret manager.
- Metrics (cache hit rate, AEMET latency and errors), structured logs and alerts when AEMET
  fails for a long time.
- Locked Python dependencies, GitHub Actions pinned by commit, images published by the
  pipeline and deployed automatically, and browser end-to-end tests of the page.

## How I worked with AI

I built this app with Claude Code, an AI coding assistant, as a pair programmer. It worked
under the rules in [`CLAUDE.md`](CLAUDE.md), the brief it read in every session:

- small steps, each one explained before it was written: the options and the reason for the
  choice;
- every important decision written down in [`docs/DECISIONS.md`](docs/DECISIONS.md);
- tests that never call AEMET, and facts about AEMET checked with real calls, never invented;
- the AEMET key never shown to the assistant: a small local script stores it and gives it only
  to the command that needs it.

The published `CLAUDE.md` is lightly edited: I removed the company's name, what the interviewer
told me by email and the day-to-day status notes.

Up to step 6 (Part 1 and the cache) I reviewed the code of every step before the next one. From
step 7 on (the front-end and everything after it) I stopped doing so to finish in time: see
["Step-by-step code review stopped from step 7"](docs/DECISIONS.md#step-by-step-code-review-stopped-from-step-7).

## Project structure

```
CLAUDE.md              The brief for Claude Code (see "How I worked with AI")
compose.yaml           Docker Compose: services api and web, volume for the cache
.github/workflows/
  ci.yml               Continuous integration (GitHub Actions)
docs/
  DECISIONS.md         Every important decision: context, options, choice, reason
backend/
  Dockerfile           Image of the API (non-root user, cache in /data)
  src/aemet_api/
    main.py            FastAPI app factory, HTTP pool, cache start-up, CORS, /health, /health/ready
    api.py             HTTP layer: parameters, validation, error codes
    service.py         Use case: download only what the cache lacks, build the dataset, find the newest data
    store.py           SQLite cache: measurements and downloaded days
    processing.py      Clean, filter, aggregate and format (pure functions)
    timezones.py       User time zones and DST gaps/overlaps
    config.py          Settings from environment variables
    logging_config.py  Logging format
    stations.py        The two Antarctic stations and their time zone
    aemet/
      client.py        AEMET client: two-step download, retries, errors
      errors.py        Our own error types
  tests/
frontend/
  Dockerfile           Image of the page: Node builds it, nginx serves it
  nginx.conf           nginx: serves the page, forwards /api and /health to the API
  index.html           The page; loads src/main.tsx
  src/
    main.tsx           Entry point: draws <App /> in the page
    App.tsx            The page and its state: form values, last answer, error, loading, newest data
    api.ts             Types that mirror the API responses, the calls, messages for errors
    query.ts           Form values -> API parameters, form checks (pure functions)
    format.ts          Dates, numbers, coverage and CSV for people (pure functions)
    chartData.ts       Records -> chart points: gaps, thinning, axis ticks (pure functions)
    components/
      QueryForm.tsx    The search form
      Results.tsx      Summary, CSV download, chart and table of one answer
      ResultsChart.tsx One line chart per data type
      ResultsTable.tsx The table with data coverage
    styles.css         Colours (light and dark) and layout
    *.test.ts          Vitest tests of the pure functions
```
