/**
 * From API records to chart points. Pure functions: easy to test.
 *
 * Two rules:
 * * A stretch without data must look like a gap, not like a straight line across it.
 *   Missing values (null) already break the line. Missing rows (the API drops aggregated
 *   periods without any valid measurement; AEMET may skip rows) get a null point added.
 * * Very long series are thinned for the chart only (one point in every N). The chart
 *   says so, and the table and the CSV keep every row.
 */
import { FIELDS, type Aggregation, type DataType, type MeasurementRecord } from "./api";

export const MAX_POINTS = 2000;

/** Normal distance between two rows. Much more than this is a gap in the data. */
const STEP_MS: Record<Aggregation, number> = {
  none: 10 * 60_000,
  hourly: 60 * 60_000,
  daily: 24 * 60 * 60_000,
  monthly: 31 * 24 * 60 * 60_000,
};

export interface Point {
  time: number; // milliseconds since 1970 (the x axis)
  value: number | null; // null breaks the line
  datetime: string; // the API's Madrid time, for the tooltip ("" for a gap)
  samples?: number; // aggregated rows only
}

export function toChartPoints(
  records: MeasurementRecord[],
  type: DataType,
  aggregation: Aggregation,
): { points: Point[]; every: number } {
  const field = FIELDS[type];
  const every = Math.max(1, Math.ceil(records.length / MAX_POINTS));
  const maxStep = 1.5 * STEP_MS[aggregation] * every;

  const points: Point[] = [];
  let previous: number | null = null;
  records.forEach((record, index) => {
    if (index % every !== 0) return;
    const time = Date.parse(record.Datetime); // the offset in the text gives the exact instant
    if (previous !== null && time - previous > maxStep) {
      points.push({ time: (previous + time) / 2, value: null, datetime: "" });
    }
    points.push({
      time,
      value: record[field.value] ?? null,
      datetime: record.Datetime,
      samples: record[field.samples],
    });
    previous = time;
  });
  return { points, every };
}

/**
 * Round y axis labels that cover the values: steps of 1, 2 or 5 (× 10, 100, 0.1...), so the
 * axis reads -2.5, -2, -1.5 instead of the -2.25, -1.8, -1.35 a plain division gives.
 */
export function niceTicks(values: number[], count = 5): number[] {
  const min = values.reduce((a, b) => Math.min(a, b));
  const max = values.reduce((a, b) => Math.max(a, b));
  if (min === max) return [min - 1, min, min + 1];
  const rough = (max - min) / (count - 1);
  const power = 10 ** Math.floor(Math.log10(rough));
  const step = [1, 2, 5, 10].map((m) => m * power).find((s) => s >= rough)!;
  const first = Math.floor(min / step);
  const last = Math.ceil(max / step);
  // toPrecision removes float noise such as 0.30000000000000004.
  return Array.from({ length: last - first + 1 }, (_, i) => Number(((first + i) * step).toPrecision(12)));
}

/**
 * About `count` x axis labels, on real rows and at a fixed step of rows. The step is a
 * multiple of `unit`: 6 rows of 10-minute data = labels on whole hours.
 */
export function pickTicks(points: Point[], count = 6, unit = 1): Point[] {
  const rows = points.filter((point) => point.datetime !== "");
  const step = Math.max(1, Math.ceil((rows.length - 1) / (count - 1) / unit) * unit);
  return rows.filter((_, index) => index % step === 0);
}
