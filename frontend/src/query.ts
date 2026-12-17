/**
 * From the form to the API request. Pure functions: easy to test.
 *
 * The API reads start and end as wall-clock times (Madrid, unless a time zone is given)
 * and does not include the end. Business users think in whole days and months, so with
 * daily and monthly aggregation the form asks for days or months and includes both ends:
 * "from 15 Jan to 16 Jan" is sent as start 2024-01-15T00:00:00, end 2024-01-17T00:00:00.
 */
import { DATA_TYPES, type Aggregation, type DataType, type StationId } from "./api";

/** The kind of date input the form shows: it depends on the aggregation. */
export type RangeKind = "datetime" | "date" | "month";

/** Values as the inputs give them: "2024-01-15T00:00", "2024-01-15" or "2024-01". */
export interface Range {
  start: string;
  end: string;
}

export interface FormValues {
  station: StationId;
  aggregation: Aggregation;
  /** One range per input kind, so switching the aggregation keeps what was typed. */
  ranges: Record<RangeKind, Range>;
  /** "" = Madrid (the API default), a preset ("+00:00", ...) or "custom". */
  timezone: string;
  /** Used when timezone is "custom": a location ("Europe/Berlin") or an offset ("+02:00"). */
  customTimezone: string;
  dataTypes: DataType[];
}

export function rangeKind(aggregation: Aggregation): RangeKind {
  if (aggregation === "daily") return "date";
  if (aggregation === "monthly") return "month";
  return "datetime";
}

/** Check the form before calling the API. Returns a message, or null when it is fine. */
export function validate(values: FormValues): string | null {
  const kind = rangeKind(values.aggregation);
  const { start, end } = values.ranges[kind];
  if (!start || !end) return "Please choose a start and an end.";
  // Values of one input kind share one format, so text order is time order.
  // Days and months include the end (it can equal the start); date-times do not.
  if (kind === "datetime" ? end <= start : end < start) return "The end must be after the start.";
  if (values.timezone === "custom" && !values.customTimezone.trim()) {
    return "Please write a time zone, for example Europe/Berlin or +02:00.";
  }
  return null;
}

/** The query string for GET /api/v1/measurements. */
export function buildParams(values: FormValues): URLSearchParams {
  const kind = rangeKind(values.aggregation);
  const { start, end } = values.ranges[kind];
  const params = new URLSearchParams({
    station: values.station,
    start: apiStart(kind, start),
    end: apiEnd(kind, end),
    aggregation: values.aggregation,
  });
  const timezone = values.timezone === "custom" ? values.customTimezone.trim() : values.timezone;
  if (timezone) params.set("location", timezone);
  for (const type of values.dataTypes) params.append("data_types", type);
  return params;
}

function apiStart(kind: RangeKind, value: string): string {
  if (kind === "date") return `${value}T00:00:00`;
  if (kind === "month") return `${value}-01T00:00:00`;
  return withSeconds(value);
}

function apiEnd(kind: RangeKind, value: string): string {
  // Days and months are included: the API end is the start of the next one.
  if (kind === "date") return `${addDays(value, 1)}T00:00:00`;
  if (kind === "month") return `${addMonths(value, 1)}-01T00:00:00`;
  return withSeconds(value);
}

/** Date-time inputs give "YYYY-MM-DDTHH:MM"; the API format has seconds. */
function withSeconds(value: string): string {
  return value.length === 16 ? `${value}:00` : value;
}

/** "2024-01-31" + 1 -> "2024-02-01". Calendar arithmetic only: no time zones involved. */
export function addDays(day: string, days: number): string {
  const [year, month, date] = day.split("-").map(Number);
  return new Date(Date.UTC(year, month - 1, date + days)).toISOString().slice(0, 10);
}

/** "2024-12" + 1 -> "2025-01". */
export function addMonths(month: string, months: number): string {
  const [year, monthNumber] = month.split("-").map(Number);
  return new Date(Date.UTC(year, monthNumber - 1 + months, 1)).toISOString().slice(0, 7);
}

/**
 * Ranges that end on `lastDay` ("2026-03-13"): that day for date-times, the 30 days up to it,
 * and the 12 complete months before the day after it.
 */
export function rangesUntil(lastDay: string): Record<RangeKind, Range> {
  const nextDay = addDays(lastDay, 1);
  const nextDayMonth = nextDay.slice(0, 7);
  return {
    datetime: { start: `${lastDay}T00:00`, end: `${nextDay}T00:00` },
    date: { start: addDays(lastDay, -29), end: lastDay },
    month: { start: addMonths(nextDayMonth, -12), end: addMonths(nextDayMonth, -1) },
  };
}

/**
 * First values of the form: the last 30 complete days, by day, all data types. When the page
 * learns where AEMET's data ends, it moves the ranges there with rangesUntil.
 */
export function defaultValues(now: Date = new Date()): FormValues {
  const pad = (n: number) => String(n).padStart(2, "0");
  const today = `${now.getFullYear()}-${pad(now.getMonth() + 1)}-${pad(now.getDate())}`;
  return {
    station: "juan_carlos_i",
    aggregation: "daily",
    ranges: rangesUntil(addDays(today, -1)),
    timezone: "",
    customTimezone: "",
    dataTypes: [...DATA_TYPES],
  };
}
