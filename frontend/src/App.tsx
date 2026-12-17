import { useEffect, useState } from "react";
import { ApiError, fetchLatest, fetchMeasurements, type MeasurementsResponse } from "./api";
import { QueryForm } from "./components/QueryForm";
import { Results } from "./components/Results";
import { formatDatetime } from "./format";
import { buildParams, defaultValues, rangesUntil, validate, type FormValues } from "./query";

/** What we know about where the selected station's published data ends. */
type Latest =
  | { status: "loading" }
  | { status: "found"; datetime: string } // Madrid time, as the API sends it
  | { status: "none" } // no data in the last 24 months
  | { status: "unknown" }; // the API could not tell (AEMET down and nothing cached, too slow...)

/**
 * The whole page. It owns the state; the components below only show it.
 *
 * State: what the form says, the last answer, an error message, whether we are waiting, where
 * the station's data ends, and whether the page is still opening.
 * Every setX(...) call makes React draw the page again with the new value.
 */
export function App() {
  const [values, setValues] = useState(() => defaultValues());
  const [response, setResponse] = useState<MeasurementsResponse | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);
  const [latest, setLatest] = useState<Latest>({ status: "loading" });
  const [opening, setOpening] = useState(true);

  async function search(query: FormValues) {
    const problem = validate(query);
    if (problem) {
      setError(problem);
      return;
    }
    setError(null);
    setLoading(true); // the previous results stay on screen, dimmed, until the new ones arrive
    try {
      setResponse(await fetchMeasurements(buildParams(query)));
    } catch (caught) {
      setResponse(null); // old results under a new error would be misleading
      setError(caught instanceof ApiError ? caught.message : "Something unexpected went wrong. Please try again.");
    } finally {
      setLoading(false);
    }
  }

  /** First load: start the form on the 30 days up to the newest data, and show them. */
  function open(datetime: string | null) {
    const first = datetime ? { ...values, ranges: rangesUntil(datetime.slice(0, 10)) } : values;
    setValues(first);
    setOpening(false);
    void search(first);
  }

  // AEMET can publish months late, so "the last 30 days" may be empty: ask where the data of
  // the station ends, when the page opens and again whenever the station changes.
  useEffect(() => {
    let current = true; // false if the station changes before the answer: then it is ignored
    setLatest({ status: "loading" });
    fetchLatest(values.station).then(
      (datetime) => {
        if (!current) return;
        setLatest(datetime ? { status: "found", datetime } : { status: "none" });
        if (opening) open(datetime);
      },
      () => {
        if (!current) return;
        setLatest({ status: "unknown" });
        if (opening) open(null); // the page still opens, on the last 30 days
      },
    );
    return () => {
      current = false;
    };
    // Only the station matters here. While the page opens the form is not shown, so the
    // values that open() uses are still the first ones.
  }, [values.station]);

  return (
    <main>
      <header className="page-header">
        <h1>Antarctic weather data</h1>
        <p className="hint">
          Measurements from the Spanish Antarctic stations, every 10 minutes since 1990. Source: AEMET OpenData.
        </p>
      </header>

      {opening ? (
        <p className="card status" aria-live="polite">
          Looking for the newest data at AEMET… It can be months behind, so the first time this takes a few
          seconds (never more than 15).
        </p>
      ) : (
        <>
          <QueryForm values={values} loading={loading} onChange={setValues} onSubmit={() => search(values)} />
          <LatestNote latest={latest} />
        </>
      )}

      {/* role="alert" and aria-live make screen readers read these messages when they appear. */}
      {error && (
        <p className="error" role="alert">
          {error}
        </p>
      )}
      {loading && (
        <p className="status" aria-live="polite">
          Getting the data… The first time a period is asked, it comes from AEMET and can take a few seconds.
        </p>
      )}

      {response ? (
        <div className={loading ? "stale" : undefined}>
          <Results response={response} />
        </div>
      ) : (
        !loading &&
        !error &&
        !opening && <p className="empty">Choose a station and a period, then press “Show data”.</p>
      )}
    </main>
  );
}

/** One line under the form: where the selected station's data ends. */
function LatestNote({ latest }: { latest: Latest }) {
  switch (latest.status) {
    case "loading":
      return <p className="hint">Looking for the newest data of this station…</p>;
    case "found":
      return <p className="hint">Newest data of this station at AEMET: {formatDatetime(latest.datetime, "none")}.</p>;
    case "none":
      return <p className="hint">AEMET has no data of this station in the last two years.</p>;
    case "unknown":
      return <p className="hint">The newest data of this station could not be checked right now.</p>;
  }
}
