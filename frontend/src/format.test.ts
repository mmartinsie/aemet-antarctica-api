import { describe, expect, it } from "vitest";
import type { MeasurementRecord } from "./api";
import { coverage, expectedSamples, formatDatetime, formatPeriod, formatTick, formatValue, toCsv } from "./format";

describe("formatDatetime", () => {
  it("keeps the Madrid time of the API text and names the offset", () => {
    expect(formatDatetime("2024-01-15T04:10:00+01:00", "none")).toBe("15 Jan 2024 04:10 CET");
    expect(formatDatetime("2024-07-15T05:00:00+02:00", "hourly")).toBe("15 Jul 2024 05:00 CEST");
  });

  it("tells apart the hour that happens twice when Madrid leaves summer time", () => {
    expect(formatDatetime("2024-10-27T02:00:00+02:00", "none")).toBe("27 Oct 2024 02:00 CEST");
    expect(formatDatetime("2024-10-27T02:00:00+01:00", "none")).toBe("27 Oct 2024 02:00 CET");
  });

  it("shows only the day or the month when aggregated", () => {
    expect(formatDatetime("2024-01-15T04:00:00+01:00", "daily")).toBe("15 Jan 2024");
    expect(formatDatetime("2024-01-01T04:00:00+01:00", "monthly")).toBe("January 2024");
  });

  it("leaves text it does not understand as it is", () => {
    expect(formatDatetime("not a date", "none")).toBe("not a date");
  });
});

describe("formatPeriod", () => {
  it("shows the last included day or month (the API end is not included)", () => {
    expect(formatPeriod("2024-01-15T04:00:00+01:00", "2024-01-17T04:00:00+01:00", "daily")).toBe(
      "15 Jan 2024 – 16 Jan 2024",
    );
    expect(formatPeriod("2023-11-01T04:00:00+01:00", "2024-02-01T04:00:00+01:00", "monthly")).toBe(
      "November 2023 – January 2024",
    );
  });

  it("says the end is not included for times", () => {
    expect(formatPeriod("2024-01-15T00:00:00+01:00", "2024-01-15T06:00:00+01:00", "hourly")).toBe(
      "15 Jan 2024 00:00 CET → 15 Jan 2024 06:00 CET (end not included)",
    );
  });
});

describe("small formatters", () => {
  it("writes short axis labels", () => {
    expect(formatTick("2024-01-15T04:10:00+01:00", "none")).toBe("15 Jan 04:10");
    expect(formatTick("2024-01-15T04:00:00+01:00", "daily")).toBe("15 Jan");
    expect(formatTick("2024-01-01T04:00:00+01:00", "monthly")).toBe("Jan 2024");
    expect(formatTick("", "daily")).toBe("");
  });

  it("rounds values to one decimal and shows a dash when there is none", () => {
    expect(formatValue(-1.25)).toBe("-1.3");
    expect(formatValue(0)).toBe("0.0");
    expect(formatValue(null)).toBe("–");
    expect(formatValue(undefined)).toBe("–");
  });
});

describe("coverage", () => {
  it("knows how many measurements a complete period has", () => {
    expect(expectedSamples("2024-01-15T05:00:00+01:00", "hourly")).toBe(6);
    expect(expectedSamples("2024-01-15T04:00:00+01:00", "daily")).toBe(144);
    expect(expectedSamples("2024-02-01T04:00:00+01:00", "monthly")).toBe(29 * 144);
    expect(expectedSamples("2024-01-15T04:10:00+01:00", "none")).toBeNull();
  });

  it("uses the data type with the fewest measurements", () => {
    const record: MeasurementRecord = {
      Station: "Meteo Station Juan Carlos I",
      Datetime: "2024-01-15T04:00:00+01:00",
      "Temperature (ºC)": 1.2,
      "Temperature samples": 144,
      "Speed (m/s)": 5.1,
      "Speed samples": 36,
    };

    expect(coverage(record, ["temperature", "speed"], "daily")).toBe(0.25);
    expect(coverage(record, ["temperature"], "daily")).toBe(1);
  });

  it("never goes over 100% (old 25-hour days at the station)", () => {
    const record: MeasurementRecord = { Station: "x", Datetime: "2014-04-27T05:00:00+02:00", "Temperature samples": 150 };

    expect(coverage(record, ["temperature"], "daily")).toBe(1);
  });
});

describe("toCsv", () => {
  it("keeps the API columns and leaves missing values empty", () => {
    const records: MeasurementRecord[] = [
      { Station: "Meteo Station Juan Carlos I", Datetime: "2024-01-15T04:10:00+01:00", "Temperature (ºC)": 1.5 },
      { Station: "Meteo Station Juan Carlos I", Datetime: "2024-01-15T04:20:00+01:00", "Temperature (ºC)": null },
    ];

    expect(toCsv(records)).toBe(
      [
        "Station,Datetime,Temperature (ºC)",
        "Meteo Station Juan Carlos I,2024-01-15T04:10:00+01:00,1.5",
        "Meteo Station Juan Carlos I,2024-01-15T04:20:00+01:00,",
      ].join("\r\n"),
    );
  });

  it("quotes cells with commas or quotes", () => {
    expect(toCsv([{ Station: 'A, "B"', Datetime: "x" }])).toBe('Station,Datetime\r\n"A, ""B""",x');
  });
});
