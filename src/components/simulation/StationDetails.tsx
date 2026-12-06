import { useEffect, useMemo, useState } from 'react';
import { api, formatDateTime, type Observation, type Station } from '../../services/api';
import { sampleForecast } from '../../services/playbackHydrology';
import { formatMetric, formatSimulationTime } from '../../services/simulationApi';
import type { SimulationResult, WaterSample } from '../../types/simulation';

interface StationDetailsProps {
  station: Station;
  result: SimulationResult;
  times: number[];
  simulationTime: string;
  chartOpen: boolean;
  onToggleChart: () => void;
  onClose: () => void;
}

export function StationDetails({ station, result, times, simulationTime, chartOpen, onToggleChart, onClose }: StationDetailsProps) {
  const [response, setResponse] = useState<{ key: string; rows: Observation[]; error: boolean } | null>(null);
  const key = `${station.id}:${result.id}`;
  const windowStart = new Date(Date.parse(result.departureTime) - 24 * 3_600_000).toISOString();
  const end = result.eta;
  useEffect(() => {
    let cancelled = false;
    const query = new URLSearchParams({ station_id: station.id, start_at: windowStart, end_at: end, limit: '4000' });
    void api.observations(`?${query}`).then(
      (rows) => { if (!cancelled) setResponse({ key, rows, error: false }); },
      () => { if (!cancelled) setResponse({ key, rows: [], error: true }); },
    );
    return () => { cancelled = true; };
  }, [key, station.id, windowStart, end]);

  const observations = useMemo(() => response?.key === key ? response.rows.filter((row) =>
    row.quality_status === 'valid' && !row.is_interpolated && Number.isFinite(row.water_level_m),
  ) : [], [response, key]);
  const target = Date.parse(simulationTime);
  const observed = observations.find((row) => Date.parse(row.observed_at) <= target);
  const stationForecast = result.playbackHydrology?.stations[station.id];
  const [predicted] = sampleForecast(times, stationForecast, target, result.forecastRun.timestepMinutes);
  const observedStatus = response?.key !== key ? 'Đang tải quan trắc' : response.error ? 'Lỗi tải quan trắc'
    : observed ? formatDateTime(observed.observed_at) : 'Thiếu quan trắc hợp lệ trong kỳ';

  return <section className="sim-station-popup" aria-label={`Thủy văn ${station.name}`} onPointerDown={(event) => event.stopPropagation()}>
    <header><div><small>{station.river}</small><h3>{station.name}</h3></div><button type="button" aria-label="Đóng thông tin trạm" onClick={onClose}>×</button></header>
    <p className="sim-station-coordinates">{station.latitude.toFixed(5)}° N · {station.longitude.toFixed(5)}° E</p>
    {result.playbackHydrology?.stationDatum === 'SOURCE_NATIVE' && <p className="sim-station-coordinates">Quan trắc và dự báo tại trạm dùng mốc gốc của trạm.</p>}
    <div className="sim-station-values">
      <div><label>Quan trắc gần nhất</label><strong className={observed ? 'observed' : 'missing'}>{formatMetric(observed?.water_level_m ?? null, 'm')}</strong><small>{observedStatus}</small></div>
      <div><label>Dự báo lúc {formatSimulationTime(simulationTime)}</label><strong className={predicted === null ? 'missing' : 'forecast'}>{formatMetric(predicted, 'm')}</strong><small>{predicted === null ? 'Thiếu dự báo tại thời điểm này' : formatDateTime(result.forecastRun.computedAt ?? result.forecastRun.createdAt)}</small></div>
    </div>
    <button type="button" className="sim-station-chart-toggle" aria-expanded={chartOpen} onClick={onToggleChart}>{chartOpen ? 'Thu gọn biểu đồ' : 'Xem biểu đồ mực nước'}</button>
    {chartOpen && <StationChart times={times} forecast={stationForecast} observations={observations} target={target}
      interval={result.forecastRun.timestepMinutes * 60_000} />}
  </section>;
}

function StationChart({ times, forecast, observations, target, interval }: {
  times: number[]; forecast: WaterSample[] | undefined; observations: Observation[]; target: number; interval: number;
}) {
  const observedData = useMemo(() => observations.toReversed().map((row) => ({
    time: Date.parse(row.observed_at), level: row.water_level_m,
  })), [observations]);
  const forecastData = useMemo(() => times.map((time, index) => ({ time, level: forecast?.[index]?.[0] ?? null })), [times, forecast]);
  const shown = observedData.filter((row) => row.time <= target);
  const points = [...shown, ...forecastData.filter((row) => row.level !== null)];
  if (!points.length) return <p className="sim-station-coordinates">Chưa có chuỗi mực nước để vẽ.</p>;
  const start = Math.min(target, ...points.map((row) => row.time));
  const end = Math.max(target, ...points.map((row) => row.time), start + 60_000);
  const levels = points.map((row) => row.level as number);
  const floor = Math.min(...levels) - 0.05;
  const ceiling = Math.max(...levels) + 0.05;
  const x = (time: number) => 31 + 222 * (time - start) / (end - start);
  const y = (level: number) => 84 - 68 * (level - floor) / (ceiling - floor);
  const line = forecastData.map(({ time, level }, index) => {
    if (level === null) return '';
    const previous = forecastData[index - 1];
    const command = previous?.level != null && time - previous.time <= interval + 1000 ? 'L' : 'M';
    return `${command}${x(time).toFixed(2)},${y(level).toFixed(2)}`;
  }).join(' ');
  const tick = (time: number) => new Intl.DateTimeFormat('vi-VN', {
    timeZone: 'Asia/Ho_Chi_Minh', day: '2-digit', month: '2-digit', hour: '2-digit', minute: '2-digit',
  }).format(time);
  return <div className="sim-station-chart">
    <svg viewBox="0 0 264 112" role="img" aria-label="Chuỗi mực nước quan trắc và dự báo theo thời gian">
      {[floor, (floor + ceiling) / 2, ceiling].map((level) => <g key={level}>
        <line x1="31" x2="253" y1={y(level)} y2={y(level)} stroke="#5c7c86" strokeDasharray="2 3" />
        <text x="26" y={y(level) + 3} textAnchor="end">{level.toFixed(2)}</text>
      </g>)}
      <text x="26" y="8" textAnchor="end">m</text>
      <text x="31" y="104">{tick(start)}</text><text x="253" y="104" textAnchor="end">{tick(end)}</text>
      <line x1={x(target)} x2={x(target)} y1="11" y2="87" stroke="#e7f2f2" strokeDasharray="3 3" />
      {shown.map(({ time, level }) => <circle key={time} cx={x(time)} cy={y(level)} r="1.7" fill="#84e5cc" />)}
      <path d={line} fill="none" stroke="#a3d5ff" strokeWidth="1.8" strokeLinejoin="round" />
      {forecastData.filter(({ level }, index) => level !== null && forecastData[index - 1]?.level == null && forecastData[index + 1]?.level == null)
        .map(({ time, level }) => <circle key={time} cx={x(time)} cy={y(level as number)} r="2" fill="#a3d5ff" />)}
    </svg>
    <div><span className="observed">● Quan trắc</span><span className="forecast">━ Dự báo</span></div>
  </div>;
}
