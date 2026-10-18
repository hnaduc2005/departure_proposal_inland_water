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
            <YAxis domain={['dataMin - 0.08', 'dataMax + 0.08']} unit=" m" tick={{ fill: '#64748b', fontSize: 11 }} axisLine={false} tickLine={false} />
            <Tooltip
              labelFormatter={(value) => `${Number(value).toFixed(1)} km`}
              formatter={(value) => [`${Number(value).toFixed(2)} m`, 'GNN-LSTM mock']}
              contentStyle={{ borderRadius: 10, border: '1px solid #cbd5e1', fontSize: 12 }}
            />
            <Legend formatter={() => 'Mực nước dự báo GNN-LSTM mock'} wrapperStyle={{ fontSize: 12 }} />
            <Line type="monotone" dataKey="waterLevel" stroke="#0284c7" strokeWidth={3} dot={{ r: 3, fill: '#fff', strokeWidth: 2 }} activeDot={{ r: 5 }} />
            <ReferenceLine x={currentDistanceKm} stroke="#ef4444" strokeWidth={2} label={{ value: 'Tàu', position: 'insideTopRight', fill: '#b91c1c', fontSize: 11 }} />
          </LineChart>
        </ResponsiveContainer>
      </div>
      <p className="sim-chart-note">Toàn bộ giá trị trên biểu đồ là dữ liệu backend giả lập. Lớp UI chỉ đọc hợp đồng <code>SimulationResult</code>.</p>
    </section>
  );
}
