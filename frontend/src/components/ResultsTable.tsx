import { FIELDS, type Aggregation, type DataType, type MeasurementRecord } from "../api";
import { coverage, formatDatetime, formatValue, LOW_COVERAGE } from "../format";

/** More rows make the page slow; the CSV download has all of them. */
const MAX_ROWS = 500;

interface Props {
  records: MeasurementRecord[];
  types: DataType[];
  aggregation: Aggregation;
}

export function ResultsTable({ records, types, aggregation }: Props) {
  const aggregated = aggregation !== "none";
  const shown = records.slice(0, MAX_ROWS);

  return (
    <>
      <div className="table-wrap">
        <table>
          <thead>
            <tr>
              <th scope="col">Date (Madrid time)</th>
              {types.map((type) => (
                <th scope="col" key={type} className="number">
                  {aggregated ? "Mean " + FIELDS[type].label.toLowerCase() : FIELDS[type].label} (
                  {FIELDS[type].unit})
                </th>
              ))}
              {aggregated && (
                <th
                  scope="col"
                  className="number"
                  title="Share of the expected 10-minute measurements behind the means"
                >
                  Data coverage
                </th>
              )}
            </tr>
          </thead>
          <tbody>
            {shown.map((record) => (
              <tr key={record.Datetime}>
                <td>{formatDatetime(record.Datetime, aggregation)}</td>
                {types.map((type) => (
                  <td key={type} className="number">
                    {formatValue(record[FIELDS[type].value])}
                  </td>
                ))}
                {aggregated && (
                  <td className="number">
                    <Coverage share={coverage(record, types, aggregation)} />
                  </td>
                )}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      {records.length > MAX_ROWS && (
        <p className="hint">
          Showing the first {MAX_ROWS} of {records.length} rows. Download the CSV to get all of them.
        </p>
      )}
    </>
  );
}

function Coverage({ share }: { share: number | null }) {
  if (share === null) return null;
  const percent = `${Math.round(share * 100)}%`;
  if (share >= LOW_COVERAGE) return <>{percent}</>;
  // Warning icon and words, never colour alone.
  return (
    <span className="low-coverage" title="Few measurements: this mean may not be representative">
      <span aria-hidden="true">⚠ </span>
      {percent}
      <span className="visually-hidden"> (few measurements)</span>
    </span>
  );
}
