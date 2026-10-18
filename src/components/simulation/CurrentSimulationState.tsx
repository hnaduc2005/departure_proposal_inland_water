import { Anchor, Clock3, Gauge, MapPin, Waves } from 'lucide-react';
import { formatSimulationTime } from '../../services/simulationApi';
import type { CurrentSimulationState } from '../../types/simulation';
import { CONDITION_META } from './simulationStatus';

interface CurrentSimulationStateProps {
  state: CurrentSimulationState;
}

export function CurrentSimulationStatePanel({ state }: CurrentSimulationStateProps) {
  const meta = CONDITION_META[state.status];
  return (
    <section className="sim-panel sim-current-panel">
      <div className="sim-panel-heading compact">
        <div><span className="sim-eyebrow">Current state</span><h3>Trạng thái hiện tại</h3></div>
        <span className={`sim-condition-pill ${meta.className}`}>{meta.label}</span>
      </div>
      <div className="sim-current-clock"><Clock3 size={17} /><span>Thời gian mô phỏng</span><strong>{formatSimulationTime(state.simulationTime)}</strong></div>
      <div className="sim-current-grid">
        <div><MapPin size={14} /><span>Vị trí</span><strong>{state.segment?.name ?? state.nextNode.name}</strong></div>
        <div><span>Quãng đường</span><strong>{state.distanceKm.toFixed(1)} km</strong></div>
        <div><Gauge size={14} /><span>Tốc độ</span><strong>{state.speedKmh.toFixed(1)} km/h</strong></div>
        <div><Waves size={14} /><span>Mực nước</span><strong>{state.waterLevelM?.toFixed(2) ?? '—'} m</strong></div>
        <div><span>Squat</span><strong>{state.squatM?.toFixed(2) ?? '—'} m</strong></div>
        <div><Anchor size={14} /><span>UKC</span><strong>{state.ukcM?.toFixed(2) ?? '—'} m</strong></div>
      </div>
    </section>
  );
}
