import { describe, expect, it } from "vitest";
import { addDays, addMonths, buildParams, defaultValues, rangesUntil, validate, type FormValues } from "./query";

function form(changes: Partial<FormValues> = {}): FormValues {
  return {
    ...defaultValues(new Date(2024, 0, 20)),
    ranges: {
      datetime: { start: "2024-01-15T00:00", end: "2024-01-15T06:00" },
      date: { start: "2024-01-15", end: "2024-01-16" },
      month: { start: "2023-11", end: "2024-01" },
    },
    ...changes,
  };
}

describe("buildParams", () => {
  it("includes both days: the end is the start of the next day", () => {
    const params = buildParams(form({ aggregation: "daily" }));

    expect(params.get("start")).toBe("2024-01-15T00:00:00");
    expect(params.get("end")).toBe("2024-01-17T00:00:00");
    expect(params.get("aggregation")).toBe("daily");
  });

  it("includes both months, across the end of the year", () => {
    const params = buildParams(form({ aggregation: "monthly" }));

    expect(params.get("start")).toBe("2023-11-01T00:00:00");
    expect(params.get("end")).toBe("2024-02-01T00:00:00");
  });

  it("sends date-times as typed, with seconds", () => {
    const params = buildParams(form({ aggregation: "hourly" }));

    expect(params.get("start")).toBe("2024-01-15T00:00:00");
    expect(params.get("end")).toBe("2024-01-15T06:00:00");
  });

  it("leaves the time zone out for Madrid, the API default", () => {
    expect(buildParams(form({ timezone: "" })).has("location")).toBe(false);
    expect(buildParams(form({ timezone: "+00:00" })).get("location")).toBe("+00:00");
    expect(
      buildParams(form({ timezone: "custom", customTimezone: " Europe/Berlin " })).get("location"),
    ).toBe("Europe/Berlin");
  });

  it("repeats data_types once per type, and sends none when none is chosen", () => {
    expect(buildParams(form({ dataTypes: ["temperature", "speed"] })).getAll("data_types")).toEqual([
      "temperature",
      "speed",
    ]);
    expect(buildParams(form({ dataTypes: [] })).has("data_types")).toBe(false);
  });
});

describe("validate", () => {
  it("accepts a valid form", () => {
    expect(validate(form())).toBeNull();
  });

  it("accepts one single day or month (both ends are included)", () => {
    const sameDay = form({ ranges: { ...form().ranges, date: { start: "2024-01-15", end: "2024-01-15" } } });
    expect(validate(sameDay)).toBeNull();
  });

  it("rejects an end before the start", () => {
    const backwards = form({ ranges: { ...form().ranges, date: { start: "2024-01-16", end: "2024-01-15" } } });
    expect(validate(backwards)).toMatch(/after the start/);
  });

  it("rejects equal date-times (the end is not included)", () => {
    const empty = form({
      aggregation: "none",
      ranges: { ...form().ranges, datetime: { start: "2024-01-15T00:00", end: "2024-01-15T00:00" } },
    });
    expect(validate(empty)).toMatch(/after the start/);
  });

  it("asks for missing dates and an empty custom time zone", () => {
    const noEnd = form({ ranges: { ...form().ranges, date: { start: "2024-01-15", end: "" } } });
    expect(validate(noEnd)).toMatch(/start and an end/);
    expect(validate(form({ timezone: "custom", customTimezone: "  " }))).toMatch(/time zone/);
  });
});

describe("calendar helpers", () => {
  it("adds days across months, years and 29 February", () => {
    expect(addDays("2024-01-31", 1)).toBe("2024-02-01");
    expect(addDays("2024-02-28", 1)).toBe("2024-02-29");
    expect(addDays("2024-01-01", -1)).toBe("2023-12-31");
  });

  it("adds months across years", () => {
    expect(addMonths("2024-12", 1)).toBe("2025-01");
    expect(addMonths("2024-01", -1)).toBe("2023-12");
  });

  it("defaults to the last 30 complete days, by day", () => {
    const values = defaultValues(new Date(2024, 2, 1, 10, 30)); // 1 March 2024, local time

    expect(values.aggregation).toBe("daily");
    expect(values.ranges.date).toEqual({ start: "2024-01-31", end: "2024-02-29" });
    expect(values.ranges.month).toEqual({ start: "2023-03", end: "2024-02" });
  });

  it("builds ranges that end on the newest day with data", () => {
    // AEMET's newest data in December 2026: 13 March 2026.
    expect(rangesUntil("2026-03-13")).toEqual({
      datetime: { start: "2026-03-13T00:00", end: "2026-03-14T00:00" },
      date: { start: "2026-02-12", end: "2026-03-13" }, // 30 days, both included
      month: { start: "2025-03", end: "2026-02" }, // March 2026 is not complete yet
    });
    // On the last day of a month, that month is complete and included.
    expect(rangesUntil("2026-03-31").month).toEqual({ start: "2025-04", end: "2026-03" });
  });
});
