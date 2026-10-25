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

interface WaterLevelChartProps {
  result: SimulationResult;
  currentDistanceKm: number;
}

export function WaterLevelChart({ result, currentDistanceKm }: WaterLevelChartProps) {
  const data = useMemo(() => result.nodes.map((node) => ({
    distance: node.distanceFromStartKm,
    name: node.name,
    waterLevel: node.waterLevelM,
    lowerLevel: node.lowerWaterLevelM,
    status: node.status,
  })), [result.nodes]);

  return (
    <section className="sim-chart-card">
      <div className="sim-chart-heading">
        <div><span className="sim-eyebrow">Route profile</span><h3>Mực nước dọc tuyến</h3></div>
        <div className="sim-chart-units"><span>Vị trí tàu</span><strong>{currentDistanceKm.toFixed(1)} km</strong></div>
      </div>
      <div className="sim-chart-wrap">
        <ResponsiveContainer width="100%" height="100%">
          <LineChart data={data} margin={{ top: 10, right: 28, left: 0, bottom: 2 }}>
            <CartesianGrid strokeDasharray="4 4" stroke="#dbe5ec" vertical={false} />
            <XAxis type="number" dataKey="distance" domain={[0, result.totalDistanceKm]} unit=" km" tick={{ fill: '#64748b', fontSize: 11 }} axisLine={{ stroke: '#cbd5e1' }} />
            <YAxis domain={['dataMin - 0.08', 'dataMax + 0.08']} unit=" m" tickFormatter={(value) => Number(value).toFixed(2)} tick={{ fill: '#64748b', fontSize: 11 }} axisLine={false} tickLine={false} />
            <Tooltip
              labelFormatter={(value) => `${Number(value).toFixed(1)} km`}
              formatter={(value, name) => [`${Number(value).toFixed(2)} m`, name]}
              contentStyle={{ borderRadius: 10, border: '1px solid #cbd5e1', fontSize: 12 }}
            />
            <Legend wrapperStyle={{ fontSize: 12 }} />
            <Line type="linear" name="Dự báo model + IDW" dataKey="waterLevel" stroke="#0284c7" strokeWidth={3} dot={{ r: 3, fill: '#fff', strokeWidth: 2 }} activeDot={{ r: 5 }} />
            <Line type="linear" dataKey="lowerLevel" name="Cận dưới" stroke="#94a3b8" strokeDasharray="4 4" dot={false} />
            <ReferenceLine x={currentDistanceKm} stroke="#ef4444" strokeWidth={2} label={{ value: 'Tàu', position: 'insideTopRight', fill: '#b91c1c', fontSize: 11 }} />
          </LineChart>
        </ResponsiveContainer>
      </div>
      <p className="sim-chart-note">Mực nước tại thời điểm tàu đến từng nút. Trạm dùng dự báo model; nút trung gian dùng IDW. UKC dùng cận dưới thấp nhất trong mỗi đoạn.</p>
    </section>
  );
}
