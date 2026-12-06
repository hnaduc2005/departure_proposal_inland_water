import { formatDateTime } from '../../services/api';
import { formatMetric } from '../../services/simulationApi';
import type { SimulationResult } from '../../types/simulation';
import { CONDITION_META } from './simulationStatus';

export function BridgeChecksPanel({ result, onSeek }: { result: SimulationResult; onSeek: (minutes: number) => void }) {
  const checks = result.bridgeChecks ?? [];
  const bridges = result.longitudinalProfile?.bridges ?? [];
  const enabled = result.configuration.checkBridges === true;
  if (!bridges.length && !enabled) return null;

  return <section className="sim-panel sim-section-metrics sim-bridge-checks" aria-label="Đánh giá qua cầu">
    <div className="sim-panel-heading"><h3>Đánh giá qua cầu</h3></div>
    {enabled ? <p className="sim-section-provenance">Dùng cận trên mực nước từ lúc mũi tàu vào đến lúc đuôi tàu rời khoang.</p>
      : <p className="sim-section-provenance">Bật “Tính tĩnh không cầu giả lập” để đánh giá khoảng hở theo chiều cao tàu và hàng.</p>}
    {!enabled && bridges.map(bridge => <div key={bridge.id} className="sim-bridge-record">
      <strong>{bridge.name}</strong><small>Km {bridge.chainageKm.toFixed(3)}{bridge.assumed && ' · giả lập'}</small>
    </div>)}
    {checks.map(check => {
      const status = CONDITION_META[check.status];
      const arrival = (Date.parse(check.arrivalTime) - Date.parse(result.departureTime)) / 60_000;
      const restricted = check.status === 'RESTRICTED';
      return <div key={check.bridgeId} className="sim-bridge-record">
        <div className="sim-panel-heading"><strong>{check.name}</strong><span className={status.className}>{status.label}</span></div>
        {check.bridgeId !== 'profile' && <small>Km {check.chainageKm.toFixed(3)}{check.assumed && ' · giả lập'} · {formatDateTime(check.arrivalTime)}</small>}
        {check.assessmentWaterLevelM != null ? <dl>
          <div><dt>Cận trên mực nước</dt><dd>{formatMetric(check.assessmentWaterLevelM, 'm')}</dd></div>
          <div><dt>Hở đỉnh / yêu cầu</dt><dd>{formatMetric(check.airGapM ?? null, 'm')} / {formatMetric(check.requiredAirGapM ?? null, 'm')}</dd></div>
          <div><dt>Dự trữ ngang mỗi bên</dt><dd>{formatMetric(check.lateralMarginM ?? null, 'm')}</dd></div>
        </dl> : <p className="sim-section-provenance">{check.reason}</p>}
        {check.assumptionNote && <details className="sim-section-provenance"><summary>Thông số giả lập</summary><p>{check.assumptionNote}</p></details>}
        {check.bridgeId !== 'profile' && Number.isFinite(arrival) && <button type="button" className="sim-section-seek"
          onClick={() => onSeek(restricted ? check.stopElapsedMinutes : arrival)}>{restricted ? 'Tới điểm dừng' : 'Tới vị trí cầu'}</button>}
      </div>;
    })}
  </section>;
}
