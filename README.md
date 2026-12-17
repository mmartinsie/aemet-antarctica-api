# AEMET Antarctica API

Web service and web page that retrieve, store and show historical weather data from the
two Spanish Antarctic stations (Juan Carlos I and Gabriel de Castilla), using AEMET OpenData.

> Work in progress. This README will grow with each part of the challenge.

## Run the backend locally

Requirements: Python 3.11 or newer.

```bash
cd backend
python -m venv .venv
source .venv/bin/activate          # Windows: .venv\Scripts\activate
pip install -e ".[dev]"

cp ../.env.example .env            # then write your AEMET key in .env
uvicorn aemet_api.main:create_app --factory --reload
```

- Health check: http://localhost:8000/health (process up) and
  http://localhost:8000/health/ready (cache database answering)
- Interactive API docs (Swagger): http://localhost:8000/docs

The SQLite cache file (`aemet_cache.sqlite3` by default, `DATABASE_PATH` to change it) is
created at start-up.

## Run the front-end locally

Requirements: Node.js 22.12 or newer. With the backend running on port 8000:

```bash
cd frontend
npm install
npm run dev                        # http://localhost:5173
```

The page calls the API at `http://localhost:8000`; to change it, copy `frontend/.env.example`
to `frontend/.env` and edit `VITE_API_URL`. The backend only answers browsers coming from the
origins in `CORS_ORIGINS` (default: `http://localhost:5173`).

What a user can do: pick a station, the kind of values (every 10 minutes, hourly, daily or
monthly means), a period and the data types; see one chart per data type and a table, with the
share of measurements behind each mean; download the rows as CSV. Daily and monthly periods are
picked as whole days and months, both included. Results are always in Madrid time.

## Example requests

```bash
# Raw 10-minute data, dates read in Madrid time (default)
curl "http://localhost:8000/api/v1/measurements?station=juan_carlos_i&start=2024-01-15T00:00:00&end=2024-01-16T00:00:00"

# Daily wind speed for a whole austral winter, dates given as UTC-3
curl "http://localhost:8000/api/v1/measurements?station=gabriel_de_castilla&start=2024-06-01T00:00:00&end=2024-09-01T00:00:00&location=-03:00&aggregation=daily&data_types=speed"
```

## Tests and lint

```bash
cd backend
pytest
ruff check . && ruff format --check .
```

Tests never call the real AEMET API: they use a fake HTTP transport and a temporary
SQLite file. On disks where `fsync` is slow (some WSL setups), keep the temporary files
in memory: `pytest --basetemp=/dev/shm/aemet-tests`.

```bash
cd frontend
npm test                           # Vitest: the pure functions (no browser, no network)
npm run build                      # type check (tsc) and production build
```

## Project structure

```
backend/
  src/aemet_api/
    main.py            FastAPI app factory, HTTP pool, cache start-up, CORS, /health, /health/ready
    api.py             HTTP layer: parameters, validation, error codes
    service.py         Use case: download only what the cache lacks, build the dataset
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
  index.html           The page; loads src/main.tsx
  src/
    main.tsx           Entry point: draws <App /> in the page
    App.tsx            The page and its state: form values, last answer, error, loading
    api.ts             Types that mirror the API response, the call, messages for errors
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
