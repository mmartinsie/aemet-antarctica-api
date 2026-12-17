# Brief for Claude Code: technical challenge (AEMET Antarctica)

## Who I am and what I need

I am a backend engineer who works in Python. This is the technical challenge of a hiring
process (Senior Software Engineer). After I submit it, I will have a live session with the
interviewer to **walk through the application and defend every decision**.

So the most important rule is this: **I must understand every line**. I prefer a smaller
solution that I can explain completely to a bigger one that I do not master.

## How I want you to work

1. **Small steps.** At the end of each step, stop and wait for my review. Do not chain
   steps without my approval.
2. **Before you code each step**, tell me in a few lines what you will do, which options
   exist, which one you choose and why. If a decision is mine to make, ask me.
3. **Talk to me in Spanish**. Code, comments, commit messages and the README go in
   **English**.
4. **Every important decision goes to `docs/DECISIONS.md`**: context, options, choice
   and reason, in 3 or 4 lines. I will use it to prepare the walkthrough session.
5. **Tests without network**: never call the real AEMET API in tests (use fake
   transports and fake sources). Tests, `ruff check` and `ruff format --check` must pass
   at the end of each step.
6. **One commit per step**, with Conventional Commits messages (`feat:`, `test:`,
   `docs:`, `chore:`). I make the commits myself after I approve the step: propose the
   message. When I ask Claude to make them, **never add a `Co-Authored-By` line**.
7. **Do not invent AEMET data.** If you need to know how AEMET answers, make a real call
   through `aemet-key run` (see "The AEMET key" below) or ask me to run it.
8. **No unnecessary dependencies.** Common, justified packages only.
9. If you think something already done is wrong, **tell me before you change it**.

## The AEMET key (for manual checks only)

- I save the key with `aemet-key set` in my own terminal (hidden prompt). It lives in
  `~/.config/aemet/api_key` (mode 600), outside the repository. `aemet-key` is a small local
  script, not part of this repository: `status`, `check`, `run CMD`, `forget`.
- Claude uses it only as `aemet-key check` or `aemet-key run CMD`, which puts
  `AEMET_API_KEY` in the environment of that one command. Claude never reads the key file,
  never prints the variable, and never runs `env`, `printenv`, `set` or `docker inspect`
  under `aemet-key run`.
- Real calls are for manual checks (a small check script, running the app against AEMET),
  few and spaced out (AEMET has a quota). Automated tests stay offline.

## The challenge (faithful summary)

The challenge simulates a request from the Business Development and Trading teams about a
possible wind energy project in Antarctica. The task is to build a "near-production"
micro-app that retrieves, stores and displays weather data from AEMET OpenData.

Deadline: about one week (around 23 December).

### Part 1: Web API (the most important part)
- FastAPI or Flask (chosen: **FastAPI**).
- Source endpoint: `/api/antartida/datos/fechaini/{fechaIniStr}/fechafin/{fechaFinStr}/estacion/{identificacion}`.
- The AEMET API key goes in an environment variable (`AEMET_API_KEY`).
- User parameters:
  - Start and end, format `AAAA-MM-DDTHH:MM:SS`.
  - Optional time zone of those dates: a location (`Europe/Berlin`) or an offset (`+02:00`).
  - Station: only "Meteo Station Gabriel de Castilla" and "Meteo Station Juan Carlos I".
  - Aggregation: None, Hourly, Daily, Monthly. **Daily and monthly follow the station's
    time zone.**
  - Data types: temperature, pressure, speed. From 0 to 3; **if none is selected, all of
    them**.
- Source data comes every 10 minutes.
- Output fields: `nombre` → Station, `fhora` → Datetime, `temp` → Temperature (ºC),
  `pres` → Pressure (hpa), `vel` → Speed (m/s).
- **Output in Europe/Madrid, including the offset** (e.g. `+01:00`).
- **Confirm the behaviour on daylight saving time (DST) changes.**
- Tests and a Git repository.

### Part 2: cache and scalability
- The traders want it for all stations: thousands of requests.
- Do not overload AEMET, which only updates its data a few times per day.
- High availability during business hours.
- **SQLite** as a cache, with good database practices, and **logging**.

### Part 3: front-end
- An interface to query the data in a table and, if possible, a chart; with supporting
  endpoints if needed.
- "No restriction", but they value concepts, code organisation and **use of TypeScript**.
- Non-technical business users: usability matters.

### What they value
Common Python packages, scalability, tests, maintainability and clarity, ease of
refactoring, a clear README and front-end usability. Anything without time goes in the
README or as a TODO.

## What we know about AEMET (checked with real calls, 16 Dec 2026)

These are the "bugs" of the source. Each one must be handled in the code, with its test,
and documented in the README.

1. **Two-step response**: the endpoint returns a JSON envelope with a URL (`datos`), and
   the data must be downloaded from that URL. The URL is signed and expires (`Expires`).
2. **Errors come with HTTP 200**: the real code is inside the JSON (`estado`).
3. **One month maximum per call**: `estado=400`, "El rango de fechas no puede ser
   superior a 1 mes".
4. **End before start**: `estado=400`. **Date without the `UTC` suffix**: `estado=400`,
   with a badly written message.
5. **"No data" is ambiguous**: a future date and a non-existent station both give
   `estado=404`.
6. **Date format in the URL**: `AAAA-MM-DDTHH:MM:SSUTC` (with `UTC` attached).
7. **`fhora` is in UTC** with a `Z` suffix: `2024-01-15T00:10:00Z`. Every 10 minutes, no
   timestamp gaps in what we tested.
8. **Missing values come as the string `"NaN"`**, not as `null`.
9. **Rows are sometimes out of order** (random).
10. **The range includes both ends**: one day returns 145 rows (144 + 1).
11. **Fields differ between stations** (Gabriel de Castilla has no `altNieve`,
    `radKjM2`, `rec`, `tsb`). The three fields we use exist in both.
12. **Inconsistent encoding**: data in ISO-8859-15, metadata in UTF-8.
13. **The metadata does not match the data**: it documents `fecha` and `hora`, but the
    data has `fhora`; `ddd` is documented as integer but comes with decimals; typo
    "Identificacivo".
14. **Gabriel de Castilla in the austral winter**: 89% of the rows of July 2024 come with
    `"NaN"`. The station is almost switched off, but the rows exist.
15. Identifiers: Juan Carlos I = `89064` ("JCI Estacion meteorologica"); Gabriel de
    Castilla = `89070` ("GdC Estacion meteorologica"). `qdato` is always 0.0.

Checked by Claude with real calls through `aemet-key` (17 Dec 2026):

16. **`fhora` is UTC**: at Juan Carlos I (15-22 Jan 2024) the centre of the `radWM2` curve
    is 16:08 in `fhora`; solar noon there is about 16:10 UTC. (`radKjM2` is always "NaN"
    in that week; `radWM2` has values.)
17. **Every row carries `identificacion` and it is the station asked for** (JCI 1990 and
    2024, GdC 2024). No filter needed.
18. **No data after 2026-03-13T19:50Z** for either station: both stop at the same instant,
    and every window from then to 17 Dec 2026 gives `estado=404`. (In 2024 the winter rows
    existed, though mostly "NaN".) The "AEMET completes a day within 3 days" assumption is
    wrong today. Handled by the cache freshness rule and the `latest` endpoint (see
    `docs/DECISIONS.md`).

## Where things are

- `README.md`: how to run the app, its architecture, the source issues and the limitations.
- `docs/DECISIONS.md`: every decision with its context, options, choice and reason.
- Checks before each commit: `pytest`, `ruff check` and `ruff format --check` in `backend/`;
  `npm test` and `npm run build` in `frontend/`.
