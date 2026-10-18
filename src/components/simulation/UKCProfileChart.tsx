import { useMemo } from 'react';
import {
  CartesianGrid,
  Legend,
  Line,
  LineChart,
  ReferenceLine,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from 'recharts';
import type { SimulationResult } from '../../types/simulation';

interface UKCProfileChartProps {
  result: SimulationResult;
  currentDistanceKm: number;
}

export function UKCProfileChart({ result, currentDistanceKm }: UKCProfileChartProps) {
  const data = useMemo(() => result.nodes.slice(1).map((node, index) => {
    const segment = result.segments[index];
    return {
      distance: node.distanceFromStartKm,
      depth: segment.availableDepthM,
      draft: segment.draftM,
      ukc: segment.ukcM,
      required: segment.requiredUKCM,
      name: segment.name,
    };
  }), [result.nodes, result.segments]);
  return (
    <section className="sim-chart-card">
      <div className="sim-chart-heading"><div><span className="sim-eyebrow">Depth & clearance</span><h3>Độ sâu khả dụng / UKC</h3></div><div className="sim-chart-units"><span>UKC nhỏ nhất</span><strong>{result.minimumUKC?.toFixed(2) ?? '—'} m</strong></div></div>
      <div className="sim-chart-wrap">
        <ResponsiveContainer width="100%" height="100%">
          <LineChart data={data} margin={{ top: 10, right: 22, left: -8, bottom: 2 }}>
            <CartesianGrid strokeDasharray="4 4" stroke="#dbe5ec" vertical={false} />
            <XAxis type="number" dataKey="distance" domain={[0, result.totalDistanceKm]} unit=" km" tick={{ fill: '#64748b', fontSize: 10 }} />
            <YAxis unit=" m" tick={{ fill: '#64748b', fontSize: 10 }} />
            <Tooltip labelFormatter={(value) => `${Number(value).toFixed(1)} km`} formatter={(value, name) => [`${Number(value).toFixed(2)} m`, name]} contentStyle={{ borderRadius: 8, fontSize: 12 }} />
            <Legend wrapperStyle={{ fontSize: 10 }} />
            <Line name="Độ sâu khả dụng" type="monotone" dataKey="depth" stroke="#0284c7" strokeWidth={2.4} dot={false} />
            <Line name="Mớn nước" type="monotone" dataKey="draft" stroke="#475569" strokeWidth={1.8} dot={false} />
            <Line name="UKC" type="monotone" dataKey="ukc" stroke="#f59e0b" strokeWidth={2.4} dot={{ r: 2 }} />
            <Line name="UKC yêu cầu" type="monotone" dataKey="required" stroke="#ef4444" strokeDasharray="6 4" dot={false} />
            <ReferenceLine x={currentDistanceKm} stroke="#0f172a" strokeWidth={1.5} />
          </LineChart>
        </ResponsiveContainer>
      </div>
    </section>
  );
}
