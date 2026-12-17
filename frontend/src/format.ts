/**
 * Showing the API's values to people. Pure functions: easy to test.
 *
 * The API already sends Madrid times with their offset ("2024-01-15T04:10:00+01:00"), so
 * we never convert time zones here: we only rewrite the text. The browser's own time zone
 * does not matter.
 */
import { FIELDS, type Aggregation, type DataType, type MeasurementRecord } from "./api";
import { addDays, addMonths } from "./query";

const SHORT_MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
const MONTHS = [
  "January", "February", "March", "April", "May", "June",
  "July", "August", "September", "October", "November", "December",
];
const ISO = /^(\d{4})-(\d{2})-(\d{2})T(\d{2}):(\d{2})(?::\d{2})?([+-]\d{2}:\d{2}|Z)$/;

/** "2024-01-15T04:10:00+01:00" -> "15 Jan 2024 04:10 CET"; only the day or month when aggregated. */
export function formatDatetime(iso: string, aggregation: Aggregation): string {
  const match = ISO.exec(iso);
  if (!match) return iso;
  const [, year, month, day, hour, minute, offset] = match;
  if (aggregation === "monthly") return `${MONTHS[Number(month) - 1]} ${year}`;
  const date = `${Number(day)} ${SHORT_MONTHS[Number(month) - 1]} ${year}`;
  if (aggregation === "daily") return date;
  return `${date} ${hour}:${minute} ${zoneName(offset)}`;
}

/** Short labels for the chart's x axis: "15 Jan 04:10", "15 Jan" or "Jan 2024". */
export function formatTick(iso: string, aggregation: Aggregation): string {
  const match = ISO.exec(iso);
  if (!match) return "";
  const [, year, month, day, hour, minute] = match;
  const shortMonth = SHORT_MONTHS[Number(month) - 1];
  if (aggregation === "monthly") return `${shortMonth} ${year}`;
  if (aggregation === "daily") return `${Number(day)} ${shortMonth}`;
  return `${Number(day)} ${shortMonth} ${hour}:${minute}`;
}

/** Madrid is on CET in winter (+01:00) and on CEST in summer (+02:00). */
function zoneName(offset: string): string {
  if (offset === "+01:00") return "CET";
  if (offset === "+02:00") return "CEST";
  return offset === "Z" ? "UTC" : `UTC${offset}`;
}

/** The period of a response, in words. The API's end is not included. */
export function formatPeriod(start: string, end: string, aggregation: Aggregation): string {
  if (aggregation === "daily") {
    const lastDay = addDays(end.slice(0, 10), -1);
    return `${formatDatetime(start, "daily")} – ${formatDatetime(`${lastDay}T00:00Z`, "daily")}`;
  }
  if (aggregation === "monthly") {
    const lastMonth = addMonths(end.slice(0, 7), -1);
    return `${formatDatetime(start, "monthly")} – ${formatDatetime(`${lastMonth}-01T00:00Z`, "monthly")}`;
  }
  return `${formatDatetime(start, aggregation)} → ${formatDatetime(end, aggregation)} (end not included)`;
}

export function formatValue(value: number | null | undefined): string {
  return value === null || value === undefined ? "–" : value.toFixed(1);
}

/** How many 10-minute measurements a complete hour, day or month has. */
export function expectedSamples(iso: string, aggregation: Aggregation): number | null {
  if (aggregation === "hourly") return 6;
  if (aggregation === "daily") return 144;
  if (aggregation === "monthly") {
    const [year, month] = iso.slice(0, 7).split("-").map(Number);
    const days = new Date(Date.UTC(year, month, 0)).getUTCDate(); // day 0 of next month = last day
    return days * 144;
  }
  return null; // raw rows are single measurements
}

/** Share (0 to 1) of the expected measurements behind the weakest mean of a row. */
export function coverage(
  record: MeasurementRecord,
  types: DataType[],
  aggregation: Aggregation,
): number | null {
  const expected = expectedSamples(record.Datetime, aggregation);
  if (expected === null || types.length === 0) return null;
  const counts = types.map((type) => record[FIELDS[type].samples] ?? 0);
  // Old days with a DST change at the station have 25 hours: never show more than 100%.
  return Math.min(1, Math.min(...counts) / expected);
}

/** Below this share, a mean is flagged as based on little data. */
export const LOW_COVERAGE = 0.5;

/** The records as CSV, with the API's column names. Values stay exactly as the API sent them. */
export function toCsv(records: MeasurementRecord[]): string {
  if (records.length === 0) return "";
  const columns = Object.keys(records[0]) as (keyof MeasurementRecord)[];
  const rows = records.map((record) => columns.map((column) => csvCell(record[column])));
  return [columns.map(csvCell), ...rows].map((cells) => cells.join(",")).join("\r\n");
}

function csvCell(value: unknown): string {
  const text = value === null || value === undefined ? "" : String(value);
  return /[",\r\n]/.test(text) ? `"${text.replaceAll('"', '""')}"` : text;
}
