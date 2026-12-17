import { CartesianGrid, Line, LineChart, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { FIELDS, type Aggregation, type DataType, type MeasurementRecord } from "../api";
import { niceTicks, pickTicks, toChartPoints, type Point } from "../chartData";
import { formatDatetime, formatTick, formatValue } from "../format";

interface Props {
  records: MeasurementRecord[];
  types: DataType[];
  aggregation: Aggregation;
}

/**
 * One small chart per data type, stacked. Each has its own y axis: temperature and
 * pressure have different units and scales, so they never share one.
 */
export function ResultsChart({ records, types, aggregation }: Props) {
  return (
    <div className="charts">
      {types.map((type) => (
        <TypeChart key={type} records={records} type={type} aggregation={aggregation} />
      ))}
    </div>
  );
}

function TypeChart({
  records,
  type,
  aggregation,
}: {
  records: MeasurementRecord[];
  type: DataType;
  aggregation: Aggregation;
}) {
  const field = FIELDS[type];
  const { points, every } = toChartPoints(records, type, aggregation);
  // Raw rows come every 10 minutes: steps of 6 rows put the labels on whole hours.
  const ticks = pickTicks(points, 6, aggregation === "none" && every === 1 ? 6 : 1);
  // The x axis is a number (milliseconds); its labels come from the API's Madrid text.
  const labels = new Map(ticks.map((point) => [point.time, point.datetime]));
  const values = points.flatMap((point) => (point.value === null ? [] : [point.value]));
  const hasData = values.length > 0;
  const yTicks = hasData ? niceTicks(values) : [];
  const title =
    aggregation === "none"
      ? `${field.label} (${field.unit})`
      : `Mean ${field.label.toLowerCase()} (${field.unit})`;

  return (
    <figure className="chart">
      <figcaption>
        <span className="chart-title">{title}</span>
        {every > 1 && (
          <span className="hint"> · showing one point in every {every}; the CSV has every row</span>
        )}
      </figcaption>
      {hasData ? (
        <ResponsiveContainer width="100%" height={220}>
          <LineChart data={points} margin={{ top: 8, right: 16, bottom: 0, left: 0 }}>
            <CartesianGrid vertical={false} stroke="var(--grid)" />
            <XAxis
              dataKey="time"
              type="number"
              domain={["dataMin", "dataMax"]}
              ticks={ticks.map((point) => point.time)}
              tickFormatter={(time: number) => formatTick(labels.get(time) ?? "", aggregation)}
              tick={{ fill: "var(--secondary)", fontSize: 12 }}
              axisLine={{ stroke: "var(--axis)" }}
              tickLine={false}
            />
            <YAxis
              type="number"
              domain={[yTicks[0], yTicks[yTicks.length - 1]]}
              ticks={yTicks}
              interval={0}
              width={52}
              tick={{ fill: "var(--secondary)", fontSize: 12 }}
              axisLine={false}
              tickLine={false}
            />
            <Tooltip
              cursor={{ stroke: "var(--axis)", strokeWidth: 1 }}
              isAnimationActive={false}
              content={({ active, payload }) => {
                const point = payload?.[0]?.payload as Point | undefined;
                if (!active || !point?.datetime) return null;
                return (
                  <div className="tooltip">
                    <div className="tooltip-date">{formatDatetime(point.datetime, aggregation)}</div>
                    <div>
                      <span className="swatch" style={{ background: `var(--series-${type})` }} />
                      {point.value === null ? "No valid measurement" : `${formatValue(point.value)} ${field.unit}`}
                    </div>
                    {point.samples !== undefined && (
                      <div className="hint">Mean of {point.samples} measurements</div>
                    )}
                  </div>
                );
              }}
            />
            <Line
              dataKey="value"
              type="linear"
              stroke={`var(--series-${type})`}
              strokeWidth={2}
              // Dots only when there are few points; null values break the line (a gap).
              dot={points.length <= 60 ? { r: 3, fill: `var(--series-${type})`, strokeWidth: 0 } : false}
              activeDot={{ r: 5, stroke: "var(--surface)", strokeWidth: 2 }}
              connectNulls={false}
              isAnimationActive={false}
            />
          </LineChart>
        </ResponsiveContainer>
      ) : (
        <p className="empty">No valid {field.label.toLowerCase()} measurements in this period.</p>
      )}
    </figure>
  );
}
