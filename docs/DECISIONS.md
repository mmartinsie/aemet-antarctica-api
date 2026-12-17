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
  (forward when exactly in the middle). The response shows the period used (`period_start`,
  `period_end`). A range too short to hold most of one period gives 422.
- **Reason:** every row is a complete period, so all means are comparable, and Madrid dates give
  the station days and months with the same dates. Extending outwards would add a whole month
  ("January" in Madrid time touches 31 December at the station); dropping would return nothing
  for a one-day request.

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
  days, consecutive days together, at most one month per call. Data is cleaned once, before saving.
- **Reason:** requests overlap (other start, other aggregation), so caching responses would
  download the same data again and again. Days give precise freshness without interval
  arithmetic. A downloaded day without rows is a real gap at AEMET, so it is not asked again.

## Cache freshness

- **Context:** AEMET adds or corrects recent data a few times per day; old data does not change.
- **Options:** one expiry time for everything; never expire; treat final and recent days apart.
- **Choice:** a day downloaded when it was already 3 days old is final: never downloaded again.
  Any other day expires after 3 hours. Both are settings (`CACHE_SETTLE_DAYS`,
  `CACHE_TTL_MINUTES`). Days that have not started yet are never requested.
- **Reason:** old data is most of what users ask for, and after one download it costs AEMET
  nothing. Recent data is at most 3 hours behind AEMET. A day becomes final only through a
  download made after it settled, so data downloaded while incomplete does not stay incomplete.
  The 3 days are an assumption to check against how late AEMET really completes a day.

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
