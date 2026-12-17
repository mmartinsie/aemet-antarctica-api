import { describe, expect, it } from "vitest";
import type { MeasurementRecord } from "./api";
import { MAX_POINTS, niceTicks, pickTicks, toChartPoints } from "./chartData";

function row(datetime: string, temperature: number | null, samples?: number): MeasurementRecord {
  return {
    Station: "Meteo Station Juan Carlos I",
    Datetime: datetime,
    "Temperature (ºC)": temperature,
    ...(samples === undefined ? {} : { "Temperature samples": samples }),
  };
}

describe("toChartPoints", () => {
  it("uses the exact instant of each row and keeps missing values as gaps", () => {
    const { points, every } = toChartPoints(
      [row("2024-01-15T04:10:00+01:00", 1.5), row("2024-01-15T04:20:00+01:00", null)],
      "temperature",
      "none",
    );

    expect(every).toBe(1);
    expect(points.map((p) => p.time)).toEqual([
      Date.parse("2024-01-15T03:10:00Z"),
      Date.parse("2024-01-15T03:20:00Z"),
    ]);
    expect(points.map((p) => p.value)).toEqual([1.5, null]);
  });

  it("adds a gap where whole periods are missing", () => {
    const { points } = toChartPoints(
      [
        row("2024-01-15T04:00:00+01:00", 1, 144),
        row("2024-01-16T04:00:00+01:00", 2, 144),
        row("2024-01-19T04:00:00+01:00", 3, 144), // 17 and 18 Jan missing
      ],
      "temperature",
      "daily",
    );

    expect(points.map((p) => p.value)).toEqual([1, 2, null, 3]);
    expect(points[2].datetime).toBe("");
    expect(points[0].samples).toBe(144);
  });

  it("does not see a gap in a short month or a summer-time change", () => {
    const { points } = toChartPoints(
      [row("2024-02-01T04:00:00+01:00", 1), row("2024-03-01T04:00:00+01:00", 2)],
      "temperature",
      "monthly",
    );
    const hours = toChartPoints(
      // Madrid 02:00 -> 03:00 on 31 March: one real hour between these rows.
      [row("2024-03-31T01:00:00+01:00", 1), row("2024-03-31T03:00:00+02:00", 2)],
      "temperature",
      "hourly",
    );

    expect(points).toHaveLength(2);
    expect(hours.points).toHaveLength(2);
  });

  it("thins very long series and says by how much", () => {
    const start = Date.parse("2024-01-01T00:00:00Z");
    const records = Array.from({ length: MAX_POINTS * 3 }, (_, i) =>
      row(new Date(start + i * 600_000).toISOString(), i),
    );

    const { points, every } = toChartPoints(records, "temperature", "none");

    expect(every).toBe(3);
    expect(points).toHaveLength(MAX_POINTS); // and no false gaps between kept points
  });
});

describe("niceTicks", () => {
  it("uses round steps that cover every value", () => {
    expect(niceTicks([-2.2, -0.5])).toEqual([-2.5, -2, -1.5, -1, -0.5]);
    expect(niceTicks([977.1, 992.9])).toEqual([975, 980, 985, 990, 995]);
    expect(niceTicks([0.1, 0.3])).toEqual([0.1, 0.15, 0.2, 0.25, 0.3]); // no 0.15000000000000002
  });

  it("gives a small range around one single value", () => {
    expect(niceTicks([4, 4])).toEqual([3, 4, 5]);
  });
});

describe("pickTicks", () => {
  it("spreads the labels over real rows, first and last included", () => {
    const { points } = toChartPoints(
      Array.from({ length: 11 }, (_, i) => row(`2024-01-${String(10 + i)}T04:00:00+01:00`, i)),
      "temperature",
      "daily",
    );

    const ticks = pickTicks(points, 3);

    expect(ticks.map((t) => t.datetime.slice(0, 10))).toEqual(["2024-01-10", "2024-01-15", "2024-01-20"]);
  });

  it("keeps the same step between labels: 12 months give one label every 3 months", () => {
    const { points } = toChartPoints(
      Array.from({ length: 12 }, (_, i) => row(`2024-${String(i + 1).padStart(2, "0")}-01T04:00:00+01:00`, i)),
      "temperature",
      "monthly",
    );

    expect(pickTicks(points).map((t) => t.datetime.slice(5, 7))).toEqual(["01", "04", "07", "10"]);
  });

  it("puts labels of 10-minute data on whole hours", () => {
    const start = Date.parse("2024-01-15T00:00:00Z");
    const records = Array.from({ length: 144 }, (_, i) => row(new Date(start + i * 600_000).toISOString(), i));
    const { points } = toChartPoints(records, "temperature", "none");

    const minutes = pickTicks(points, 6, 6).map((t) => t.datetime.slice(14, 16));

    expect(new Set(minutes)).toEqual(new Set(["00"]));
  });
});
