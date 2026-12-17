import type { FormEvent } from "react";
import { DATA_TYPES, FIELDS, STATIONS, type Aggregation, type DataType, type StationId } from "../api";
import { rangeKind, type FormValues, type RangeKind } from "../query";

const AGGREGATIONS: { value: Aggregation; label: string; hint: string }[] = [
  {
    value: "none",
    label: "Every 10 min",
    hint: "Every measurement, one every 10 minutes. For long periods, hourly or daily values are easier to read.",
  },
  { value: "hourly", label: "Hourly", hint: "Mean of each hour." },
  { value: "daily", label: "Daily", hint: "Mean of each day. Days follow the station's local time (UTC−3)." },
  { value: "monthly", label: "Monthly", hint: "Mean of each month, in the station's local time (UTC−3)." },
];

const TIMEZONES = [
  { value: "", label: "Madrid (default)" },
  { value: "Antarctica/Palmer", label: "Station local time" },
  { value: "+00:00", label: "UTC" },
  { value: "custom", label: "Other…" },
];

/** The date inputs change with the aggregation: whole days and months for daily and monthly. */
const RANGE_INPUTS: Record<RangeKind, { type: string; from: string; to: string }> = {
  datetime: { type: "datetime-local", from: "From", to: "To (not included)" },
  date: { type: "date", from: "From day", to: "To day (included)" },
  month: { type: "month", from: "From month", to: "To month (included)" },
};

interface Props {
  values: FormValues;
  loading: boolean;
  onChange: (values: FormValues) => void;
  onSubmit: () => void;
}

/** The search form. It holds no state: App owns the values and gets every change. */
export function QueryForm({ values, loading, onChange, onSubmit }: Props) {
  const kind = rangeKind(values.aggregation);
  const range = values.ranges[kind];
  const inputs = RANGE_INPUTS[kind];
  const hint = AGGREGATIONS.find((a) => a.value === values.aggregation)?.hint;

  // Each input changes one value and keeps the others.
  function set<K extends keyof FormValues>(key: K, value: FormValues[K]) {
    onChange({ ...values, [key]: value });
  }
  function setRange(part: "start" | "end", value: string) {
    set("ranges", { ...values.ranges, [kind]: { ...range, [part]: value } });
  }
  function toggleType(type: DataType, checked: boolean) {
    const chosen = checked ? [...values.dataTypes, type] : values.dataTypes.filter((t) => t !== type);
    set("dataTypes", DATA_TYPES.filter((t) => chosen.includes(t))); // always the same order
  }
  function submit(event: FormEvent) {
    event.preventDefault(); // stay on the page: we fetch the data ourselves
    onSubmit();
  }

  return (
    <form className="card query-form" onSubmit={submit}>
      <div className="field">
        <label htmlFor="station">Station</label>
        <select
          id="station"
          value={values.station}
          onChange={(e) => set("station", e.target.value as StationId)}
        >
          {STATIONS.map((station) => (
            <option key={station.id} value={station.id}>
              {station.name}
            </option>
          ))}
        </select>
      </div>

      <fieldset className="field wide">
        <legend>Values</legend>
        <div className="segmented">
          {AGGREGATIONS.map((option) => (
            <label key={option.value} className={option.value === values.aggregation ? "selected" : ""}>
              <input
                type="radio"
                name="aggregation"
                value={option.value}
                checked={option.value === values.aggregation}
                onChange={() => set("aggregation", option.value)}
              />
              {option.label}
            </label>
          ))}
        </div>
      </fieldset>

      <div className="field">
        <label htmlFor="start">{inputs.from}</label>
        <input
          id="start"
          type={inputs.type}
          required
          value={range.start}
          onChange={(e) => setRange("start", e.target.value)}
        />
      </div>

      <div className="field">
        <label htmlFor="end">{inputs.to}</label>
        <input
          id="end"
          type={inputs.type}
          required
          value={range.end}
          onChange={(e) => setRange("end", e.target.value)}
        />
      </div>

      <div className="field">
        <label htmlFor="timezone">Time zone of these dates</label>
        <select id="timezone" value={values.timezone} onChange={(e) => set("timezone", e.target.value)}>
          {TIMEZONES.map((zone) => (
            <option key={zone.value} value={zone.value}>
              {zone.label}
            </option>
          ))}
        </select>
        {values.timezone === "custom" && (
          <input
            aria-label="Other time zone"
            placeholder="Europe/Berlin or +02:00"
            value={values.customTimezone}
            onChange={(e) => set("customTimezone", e.target.value)}
          />
        )}
      </div>

      <fieldset className="field">
        <legend>Data</legend>
        <div className="checks">
          {DATA_TYPES.map((type) => (
            <label key={type}>
              <input
                type="checkbox"
                checked={values.dataTypes.includes(type)}
                onChange={(e) => toggleType(type, e.target.checked)}
              />
              {FIELDS[type].label}
            </label>
          ))}
        </div>
        {values.dataTypes.length === 0 && <p className="hint">None selected: all are shown.</p>}
      </fieldset>

      <div className="actions wide">
        <button type="submit" disabled={loading}>
          {loading ? "Loading…" : "Show data"}
        </button>
        <p className="hint">{hint} Results are always shown in Madrid time.</p>
      </div>
    </form>
  );
}
