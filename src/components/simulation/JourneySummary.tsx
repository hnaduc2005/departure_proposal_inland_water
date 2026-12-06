import { AlertTriangle, Anchor, Clock3, Flag, Route as RouteIcon } from 'lucide-react';
import type { SimulationResult } from '../../types/simulation';
import { formatDateTime, type DecisionOption } from '../../services/api';
import { formatDuration, formatMetric, formatSimulationTime } from '../../services/simulationApi';

interface JourneySummaryProps {
  result: SimulationResult;
  currentDistanceKm: number;
  recommended?: DecisionOption;
  comparing: boolean;
  comparisonIssue?: string | null;
  onCompare: () => void;
  onRetry?: () => void;
}

export function JourneySummary({ result, currentDistanceKm, recommended, comparing, comparisonIssue, onCompare, onRetry }: JourneySummaryProps) {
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
        <h3>Hành trình</h3>
        <span className={`sim-overall-status ${overallClass}`}>{overallLabel}</span>
      </div>
      <div className="sim-route-name"><RouteIcon size={18} /><div><strong>{result.route.origin} → {result.route.destination}</strong><small>{result.route.river} · {result.configuration.checkBridges ? 'UKC và cầu giả lập' : 'Đánh giá UKC'}</small></div></div>
      <div className="sim-summary-grid">
        <div><span>Khởi hành</span><strong>{formatSimulationTime(summary.departure)}</strong></div>
        <div><span>ETA cập nhật</span><strong>{formatSimulationTime(summary.eta)}</strong></div>
        <div><span>Quãng đường</span><strong>{result.totalDistanceKm.toFixed(0)} km</strong></div>
        <div><span>Thời gian</span><strong>{formatDuration(summary.totalTravelTimeMinutes)}</strong></div>
        <div><span>Tốc độ TB</span><strong>{summary.averageSpeedKmh.toFixed(1)} km/h</strong></div>
        <div><span>UKC đánh giá nhỏ nhất toàn tuyến</span><strong>{summary.minimumUKCM?.toFixed(2) ?? '—'} m</strong></div>
      </div>
      <div aria-live="polite">
        <div className="sim-spec-row"><span>Khởi hành đề xuất</span><strong>{comparing ? 'Đang so sánh giờ đi…' : recommended?.feasible
          ? formatDateTime(recommended.departure_at) : recommended ? 'Hoãn khởi hành' : 'Chưa đủ dữ liệu'}</strong></div>
        {recommended && !recommended.feasible && <p>Giờ mô phỏng gần đạt ngưỡng nhất: {formatDateTime(recommended.departure_at)}. Dự trữ thấp nhất {formatMetric(recommended.minimum_safety_margin_m, 'm')} tại {recommended.bottleneck_name}.</p>}
        {comparisonIssue && <p>{comparisonIssue}</p>}
        <button className="btn-secondary" onClick={onCompare}>Xem các giờ khởi hành</button>
        {onRetry && <button className="btn-secondary" onClick={onRetry}>Tính lại đề xuất</button>}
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
