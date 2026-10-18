import { useMemo } from 'react';
import {
  Bar,
  BarChart,
  CartesianGrid,
  Legend,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from 'recharts';
import type { SimulationResult } from '../../types/simulation';

interface SpeedProfileChartProps {
  result: SimulationResult;
}

export function SpeedProfileChart({ result }: SpeedProfileChartProps) {
  const data = useMemo(() => result.segments.map((segment) => ({
    segment: `S${String(segment.sequence).padStart(2, '0')}`,
    initial: segment.initialSpeedKmh,
    recommended: segment.recommendedSpeedKmh,
  })), [result.segments]);
  return (
    <section className="sim-chart-card sim-speed-chart">
      <div className="sim-chart-heading"><div><span className="sim-eyebrow">Speed optimization</span><h3>Speed profile theo Segment</h3></div><strong>{result.summary.speedAdjustmentCount} điều chỉnh</strong></div>
      <div className="sim-chart-wrap">
        <ResponsiveContainer width="100%" height="100%">
          <BarChart data={data} margin={{ top: 10, right: 18, left: -12, bottom: 0 }}>
            <CartesianGrid strokeDasharray="4 4" stroke="#dbe5ec" vertical={false} />
            <XAxis dataKey="segment" tick={{ fill: '#64748b', fontSize: 10 }} />
            <YAxis unit=" km/h" tick={{ fill: '#64748b', fontSize: 10 }} />
            <Tooltip formatter={(value, name) => [`${Number(value)} km/h`, name === 'initial' ? 'Ban đầu' : 'Đề xuất']} contentStyle={{ borderRadius: 8, fontSize: 12 }} />
            <Legend formatter={(value) => value === 'initial' ? 'Tốc độ ban đầu' : 'Tốc độ đề xuất'} wrapperStyle={{ fontSize: 11 }} />
            <Bar dataKey="initial" fill="#94a3b8" radius={[3, 3, 0, 0]} />
            <Bar dataKey="recommended" fill="#0284c7" radius={[3, 3, 0, 0]} />
          </BarChart>
        </ResponsiveContainer>
      </div>
    </section>
  );
}
