import { AlertTriangle, Anchor, Clock3, Flag, Route as RouteIcon } from 'lucide-react';
import type { SimulationResult } from '../../types/simulation';
import { formatDuration, formatSimulationTime } from '../../services/simulationApi';

interface JourneySummaryProps {
  result: SimulationResult;
  currentDistanceKm: number;
}

export function JourneySummary({ result, currentDistanceKm }: JourneySummaryProps) {
  const { summary } = result;
  const overallLabel = summary.overallStatus === 'RESTRICTED'
    ? 'Có hạn chế'
    : summary.overallStatus === 'INSUFFICIENT_DATA'
      ? 'Chưa đủ dữ liệu'
      : summary.overallStatus === 'CAUTION' ? 'Có cảnh báo' : 'Phù hợp';
  const overallClass = summary.overallStatus === 'RESTRICTED'
    ? 'restricted'
    : summary.overallStatus === 'INSUFFICIENT_DATA'
      ? 'unknown'
      : summary.overallStatus === 'CAUTION' ? 'warning' : 'safe';

  return (
    <section className="sim-panel sim-summary-panel">
      <div className="sim-panel-heading">
        <div><span className="sim-eyebrow">Hành trình đang nạp</span><h3>Tổng quan hành trình</h3></div>
        <span className={`sim-overall-status ${overallClass}`}>{overallLabel}</span>
      </div>
      <div className="sim-route-name"><RouteIcon size={18} /><div><strong>{result.route.name}</strong><small>{result.route.river}</small></div></div>
      <div className="sim-summary-grid">
        <div><span>Khởi hành</span><strong>{formatSimulationTime(summary.departure)}</strong></div>
        <div><span>ETA cập nhật</span><strong>{formatSimulationTime(summary.eta)}</strong></div>
        <div><span>Quãng đường</span><strong>{result.totalDistanceKm.toFixed(0)} km</strong></div>
        <div><span>Thời gian</span><strong>{formatDuration(summary.totalTravelTimeMinutes)}</strong></div>
        <div><span>Tốc độ TB</span><strong>{summary.averageSpeedKmh.toFixed(1)} km/h</strong></div>
        <div><span>UKC nhỏ nhất</span><strong>{summary.minimumUKCM?.toFixed(2) ?? '—'} m</strong></div>
      </div>
      <div className="sim-progress-copy"><span>Tiến độ hành trình</span><strong>{currentDistanceKm.toFixed(1)} / {result.totalDistanceKm.toFixed(0)} km</strong></div>
      <div className="sim-mini-progress"><span style={{ width: `${Math.min(100, currentDistanceKm / result.totalDistanceKm * 100)}%` }} /></div>
      <div className="sim-summary-counts">
        <span><Anchor size={15} /> {result.nodes.length} node</span>
        <span className="warning"><AlertTriangle size={15} /> {summary.warningCount} cảnh báo</span>
        <span className="restricted"><Flag size={15} /> {summary.restrictedCount} hạn chế</span>
        <span><Clock3 size={15} /> {summary.speedAdjustmentCount} lần giảm tốc</span>
      </div>
    </section>
  );
}
