import { useState } from "react";
import { ApiError, fetchMeasurements, type MeasurementsResponse } from "./api";
import { QueryForm } from "./components/QueryForm";
import { Results } from "./components/Results";
import { buildParams, defaultValues, validate } from "./query";

/**
 * The whole page. It owns the state; the components below only show it.
 *
 * State: what the form says, the last answer, an error message and whether we are waiting.
 * Every setX(...) call makes React draw the page again with the new value.
 */
export function App() {
  const [values, setValues] = useState(() => defaultValues());
  const [response, setResponse] = useState<MeasurementsResponse | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);

  async function search() {
    const problem = validate(values);
    if (problem) {
      setError(problem);
      return;
    }
    setError(null);
    setLoading(true); // the previous results stay on screen, dimmed, until the new ones arrive
    try {
      setResponse(await fetchMeasurements(buildParams(values)));
    } catch (caught) {
      setResponse(null); // old results under a new error would be misleading
      setError(caught instanceof ApiError ? caught.message : "Something unexpected went wrong. Please try again.");
    } finally {
      setLoading(false);
    }
  }

  return (
    <main>
      <header className="page-header">
        <h1>Antarctic weather data</h1>
        <p className="hint">
          Measurements from the Spanish Antarctic stations, every 10 minutes since 1990. Source: AEMET OpenData.
        </p>
      </header>

      <QueryForm values={values} loading={loading} onChange={setValues} onSubmit={search} />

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
        !error && <p className="empty">Choose a station and a period, then press “Show data”.</p>
      )}
    </main>
  );
}
