import { typesIn, type MeasurementsResponse } from "../api";
import { formatPeriod, toCsv } from "../format";
import { ResultsChart } from "./ResultsChart";
import { ResultsTable } from "./ResultsTable";

const AGGREGATION_NAMES = {
  none: "every 10 minutes",
  hourly: "hourly means",
  daily: "daily means",
  monthly: "monthly means",
};

/** Everything about one answer of the API. It only reads the answer, never the form. */
export function Results({ response }: { response: MeasurementsResponse }) {
  const { aggregation, data } = response;
  const types = typesIn(response);

  return (
    <section className="results" aria-label="Results">
      <header className="results-header">
        <div>
          <h2>{response.station}</h2>
          <p className="hint">
            {formatPeriod(response.period_start, response.period_end, aggregation)} ·{" "}
            {AGGREGATION_NAMES[aggregation]} · {data.length} rows · times in Madrid time
          </p>
        </div>
        {data.length > 0 && (
          <button type="button" className="secondary" onClick={() => downloadCsv(response)}>
            Download CSV
          </button>
        )}
      </header>

      {data.length === 0 ? (
        <p className="card empty">
          There are no measurements for this station and period. AEMET can publish Antarctic data months late:
          see the newest data under the form.
        </p>
      ) : (
        <>
          <div className="card">
            <ResultsChart records={data} types={types} aggregation={aggregation} />
          </div>
          <div className="card">
            <ResultsTable records={data} types={types} aggregation={aggregation} />
          </div>
        </>
      )}
    </section>
  );
}

/** Save the rows as a file: the browser downloads a link to data we already have. */
function downloadCsv(response: MeasurementsResponse) {
  const blob = new Blob([toCsv(response.data)], { type: "text/csv;charset=utf-8" });
  const url = URL.createObjectURL(blob);
  const link = document.createElement("a");
  link.href = url;
  link.download = `${response.station} ${response.period_start.slice(0, 10)} ${response.aggregation}.csv`;
  link.click();
  URL.revokeObjectURL(url);
}
