import { afterEach, describe, expect, it, vi } from "vitest";
import {
  ApiError,
  errorMessage,
  fetchLatest,
  fetchMeasurements,
  typesIn,
  type MeasurementsResponse,
} from "./api";

describe("errorMessage", () => {
  it("shows our own clear 422 messages as they are", () => {
    const body = { detail: "The range is too short for daily aggregation: it must include most of one station day" };

    expect(errorMessage(422, body)).toBe(body.detail);
  });

  it("replaces FastAPI's technical list of errors with one sentence", () => {
    const body = { detail: [{ loc: ["query", "start"], msg: "Input should be a valid datetime" }] };

    expect(errorMessage(422, body)).toBe("Some values in the form are not valid. Please check them.");
  });

  it("hides technical details of a bad answer from AEMET", () => {
    expect(errorMessage(502, { detail: "AEMET rejected the API key" })).toMatch(/could not use/);
  });

  it("explains that AEMET is down, with or without a detail", () => {
    expect(errorMessage(503, { detail: "AEMET is not available. Try again later." })).toBe(
      "AEMET is not available. Try again later.",
    );
    expect(errorMessage(503, null)).toMatch(/AEMET is not available right now/);
  });

  it("gives a general message for anything else", () => {
    expect(errorMessage(500, null)).toMatch(/error 500/);
  });
});

describe("fetchMeasurements", () => {
  afterEach(() => vi.unstubAllGlobals());

  it("turns a network failure into a message for the user", async () => {
    vi.stubGlobal("fetch", () => Promise.reject(new TypeError("Failed to fetch")));

    await expect(fetchMeasurements(new URLSearchParams())).rejects.toThrow(ApiError);
    await expect(fetchMeasurements(new URLSearchParams())).rejects.toThrow(/cannot be reached/);
  });

  it("turns an error answer into a message for the user", async () => {
    vi.stubGlobal("fetch", () =>
      Promise.resolve(new Response(JSON.stringify({ detail: "Bad range" }), { status: 422 })),
    );

    await expect(fetchMeasurements(new URLSearchParams())).rejects.toThrow("Bad range");
  });

  it("calls the measurements endpoint with the query string", async () => {
    let calledUrl = "";
    vi.stubGlobal("fetch", (url: string) => {
      calledUrl = url;
      return Promise.resolve(new Response(JSON.stringify({ data: [] }), { status: 200 }));
    });

    await fetchMeasurements(new URLSearchParams({ station: "juan_carlos_i" }));

    expect(calledUrl).toBe("http://localhost:8000/api/v1/measurements?station=juan_carlos_i");
  });
});

describe("fetchLatest", () => {
  afterEach(() => vi.unstubAllGlobals());

  it("returns where the station's data ends, or null", async () => {
    const calledUrls: string[] = [];
    const answers = ["2026-03-13T20:50:00+01:00", null];
    vi.stubGlobal("fetch", (url: string) => {
      calledUrls.push(url);
      const body = { station: "Meteo Station Juan Carlos I", latest: answers.shift() };
      return Promise.resolve(new Response(JSON.stringify(body), { status: 200 }));
    });

    expect(await fetchLatest("juan_carlos_i")).toBe("2026-03-13T20:50:00+01:00");
    expect(await fetchLatest("gabriel_de_castilla")).toBeNull();
    expect(calledUrls).toEqual([
      "http://localhost:8000/api/v1/stations/juan_carlos_i/latest",
      "http://localhost:8000/api/v1/stations/gabriel_de_castilla/latest",
    ]);
  });

  it("gives up after its time limit", async () => {
    // A server that never answers; like the real fetch, it stops when the signal aborts.
    vi.stubGlobal(
      "fetch",
      (_url: string, init: RequestInit) =>
        new Promise((_resolve, reject) => init.signal?.addEventListener("abort", () => reject(init.signal?.reason))),
    );

    await expect(fetchLatest("juan_carlos_i", 20)).rejects.toThrow(/taking too long/);
  });

  it("explains errors like the other calls", async () => {
    vi.stubGlobal("fetch", () =>
      Promise.resolve(new Response(JSON.stringify({ detail: "AEMET is down" }), { status: 503 })),
    );

    await expect(fetchLatest("juan_carlos_i")).rejects.toThrow("AEMET is down");
  });
});

describe("typesIn", () => {
  it("finds the data types of a response in a fixed order", () => {
    const response = {
      data: [{ Station: "x", Datetime: "y", "Speed (m/s)": 1, "Temperature (ºC)": null }],
    } as unknown as MeasurementsResponse;

    expect(typesIn(response)).toEqual(["temperature", "speed"]);
    expect(typesIn({ ...response, data: [] })).toEqual([]);
  });
});
