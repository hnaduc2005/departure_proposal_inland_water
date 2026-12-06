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
import type { SimulationResult, WaterSample } from '../../types/simulation';
import { formatSimulationTime } from '../../services/simulationApi';
import type { LongitudinalModel } from '../../services/longitudinalSimulation';

interface WaterLevelChartProps {
  result: SimulationResult;
  currentDistanceKm: number;
  samples: WaterSample[];
  simulationTime: string;
  model?: LongitudinalModel;
  elapsed: number;
}

export function WaterLevelChart({ result, currentDistanceKm, samples, simulationTime, model, elapsed }: WaterLevelChartProps) {
  const data = useMemo(() => {
    const byDistance = new Map(result.route.nodes.map((node, index) => [node.distanceFromStartKm, samples[index]]));
    const distances = [...new Set([...byDistance.keys(), ...(model?.bedKnots ?? [])])].sort((a, b) => a - b);
    return distances.map((distance) => ({
      distance,
      waterLevel: model && !model.datumAligned ? null : byDistance.has(distance) ? byDistance.get(distance)?.[0] : model?.water(distance, elapsed),
      lowerLevel: byDistance.get(distance)?.[1],
      bed: model?.bed(distance),
    }));
  }, [result.route.nodes, samples, model, elapsed]);

  return (
    <section className="sim-chart-card">
      <div className="sim-chart-heading">
        <h3>{model ? 'Cao độ mặt nước và đáy dọc tuyến' : 'Mực nước dọc tuyến'} lúc {formatSimulationTime(simulationTime)}</h3>
        <div className="sim-chart-units"><span>Vị trí tàu</span><strong>{currentDistanceKm.toFixed(1)} km</strong></div>
      </div>
      {model || samples.some(([level]) => level !== null) ? <div className="sim-chart-wrap">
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
            <Line type="linear" name="Dự báo model + nội suy" dataKey="waterLevel" stroke="#0284c7" strokeWidth={3} dot={{ r: 3, fill: '#fff', strokeWidth: 2 }} isAnimationActive={false} />
            {model ? <Line type="linear" dataKey="bed" name={model.fillBedGaps ? 'Đáy kịch bản (đo + nội suy)' : model.sampled ? 'Điểm đáy 2018 gần tuyến (Hòn Dấu)' : model.surveyed ? 'Đáy khảo sát' : 'Đáy giả định'} stroke="#a16d42" strokeWidth={2} dot={false} isAnimationActive={false} />
              : <Line type="linear" dataKey="lowerLevel" name="Cận dưới" stroke="#64748b" strokeDasharray="4 4" dot={false} isAnimationActive={false} />}
            <ReferenceLine x={currentDistanceKm} stroke="#ef4444" strokeWidth={2} label={{ value: 'Tàu', position: 'insideTopRight', fill: '#b91c1c', fontSize: 11 }} />
          </LineChart>
        </ResponsiveContainer>
      </div> : <div className="sim-chart-wrap empty-state">Chưa có dự báo cho thời điểm đang xem.</div>}
      <p className="sim-chart-note">{model && !model.datumAligned ? 'Chỉ hiển thị đáy Hòn Dấu; mực nước dự báo còn ở mốc gốc, chưa ghép chung trục cao độ. Khoảng trống là nơi thiếu điểm đo trong bán kính cho phép.' : model ? 'Cao độ đáy theo lý trình. Mặt nước hiển thị cùng thời điểm trên toàn tuyến.' : 'Dự báo tại các trạm và nội suy theo model tại các nút, cùng một thời điểm. UKC dùng cận dưới thấp nhất trong khoảng tàu qua đoạn.'}</p>
    </section>
  );
}
