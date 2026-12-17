/**
 * Talking to our backend: the types of its JSON and the calls to its endpoints.
 * The types mirror the responses in backend/src/aemet_api/api.py.
 */

export type StationId = "juan_carlos_i" | "gabriel_de_castilla";
export type Aggregation = "none" | "hourly" | "daily" | "monthly";
export type DataType = "temperature" | "pressure" | "speed";

type ValueField = "Temperature (ºC)" | "Pressure (hpa)" | "Speed (m/s)";
type SamplesField = "Temperature samples" | "Pressure samples" | "Speed samples";

/** One row of the response. Only the data types that were asked for are present. */
export type MeasurementRecord = {
  Station: string;
  /** Madrid time with its offset, e.g. "2024-01-15T04:00:00+01:00". */
  Datetime: string;
} & Partial<Record<ValueField, number | null>> & // null = no valid measurement
  Partial<Record<SamplesField, number>>; // aggregated rows only

export interface MeasurementsResponse {
  station: string;
  aggregation: Aggregation;
  timezone: string;
  /** Period actually covered, in Madrid time. The end is not included. */
  period_start: string;
  period_end: string;
  count: number;
  data: MeasurementRecord[];
}

/** The two stations the challenge allows, with the names the API uses. */
export const STATIONS: { id: StationId; name: string }[] = [
  { id: "juan_carlos_i", name: "Meteo Station Juan Carlos I" },
  { id: "gabriel_de_castilla", name: "Meteo Station Gabriel de Castilla" },
];

export const DATA_TYPES: DataType[] = ["temperature", "pressure", "speed"];

/** How each data type is called in the API response and shown to people. */
export const FIELDS: Record<
  DataType,
  { label: string; unit: string; value: ValueField; samples: SamplesField }
> = {
  temperature: {
    label: "Temperature",
    unit: "ºC",
    value: "Temperature (ºC)",
    samples: "Temperature samples",
  },
  pressure: { label: "Pressure", unit: "hPa", value: "Pressure (hpa)", samples: "Pressure samples" },
  speed: { label: "Wind speed", unit: "m/s", value: "Speed (m/s)", samples: "Speed samples" },
};

/** The data types present in a response (the API returns all three when none is asked). */
export function typesIn(response: MeasurementsResponse): DataType[] {
  const first = response.data[0];
  return first ? DATA_TYPES.filter((type) => FIELDS[type].value in first) : [];
}

const API_URL = import.meta.env.VITE_API_URL ?? "http://localhost:8000";

/** An error whose message is written for the user. */
export class ApiError extends Error {}

export function fetchMeasurements(params: URLSearchParams): Promise<MeasurementsResponse> {
  return getJson<MeasurementsResponse>(`/api/v1/measurements?${params}`);
}

/** Response of GET /api/v1/stations/{station}/latest. */
interface LatestResponse {
  station: string;
  /** Newest measurement with a valid value, Madrid time; null if none in the last 24 months. */
  latest: string | null;
}

/**
 * Where the station's published data ends: AEMET can be months late.
 * The page waits for this before it opens, so the wait has a limit (the server keeps looking
 * and fills its cache, so the next time is fast).
 */
export async function fetchLatest(station: StationId, timeoutMs = 15_000): Promise<string | null> {
  const path = `/api/v1/stations/${station}/latest`;
  return (await getJson<LatestResponse>(path, AbortSignal.timeout(timeoutMs))).latest;
}

/** GET one of our endpoints. Any failure becomes an ApiError with a message for the user. */
async function getJson<T>(path: string, signal?: AbortSignal): Promise<T> {
  let response: Response;
  try {
    response = await fetch(`${API_URL}${path}`, { signal });
  } catch (caught) {
    if (caught instanceof DOMException && caught.name === "TimeoutError") {
      throw new ApiError("The data service is taking too long. Please try again later.");
    }
    // fetch only fails like this when there is no answer at all (network, server down, CORS).
    throw new ApiError("The data service cannot be reached. Check your connection and try again.");
  }
  if (!response.ok) {
    const body: unknown = await response.json().catch(() => null);
    throw new ApiError(errorMessage(response.status, body));
  }
  return (await response.json()) as T;
}

/** Turn an error answer of the API into a message for a business user. */
export function errorMessage(status: number, body: unknown): string {
  const detail =
    typeof body === "object" && body !== null && "detail" in body && typeof body.detail === "string"
      ? body.detail
      : null;

  switch (status) {
    case 422:
      // Our own checks send one clear sentence; FastAPI's automatic checks send a list.
      return detail ?? "Some values in the form are not valid. Please check them.";
    case 503:
      return detail ?? "AEMET is not available right now. Please try again in a few minutes.";
    case 502:
      // The detail is technical here (for example, our API key was rejected).
      return "AEMET sent an answer we could not use. Please try again later.";
    default:
      return `Something went wrong on our side (error ${status}). Please try again later.`;
  }
}
