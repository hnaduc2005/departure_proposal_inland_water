import { AlertTriangle, ChevronRight } from 'lucide-react';
import type { SimulationResult } from '../../types/simulation';
import { CONDITION_META } from './simulationStatus';

interface WarningPanelProps {
  result: SimulationResult;
  onSelectSegment: (segmentId: string) => void;
}

export function WarningPanel({ result, onSelectSegment }: WarningPanelProps) {
  return (
    <section className="sim-panel sim-warning-panel">
      <div className="sim-panel-heading compact">
        <div><span className="sim-eyebrow">Constraint checks</span><h3>Cảnh báo hành trình</h3></div>
        <AlertTriangle size={19} />
      </div>
      {result.warnings.length === 0 ? (
        <p className="sim-no-warning">Không có cảnh báo trong kịch bản hiện tại.</p>
      ) : (
        <div className="sim-warning-list">
          {result.warnings.map((warning) => {
            const meta = CONDITION_META[warning.severity];
            return (
              <button key={warning.id} type="button" onClick={() => onSelectSegment(warning.segmentId)}>
                <i style={{ background: meta.color }} />
                <span><strong>{warning.title}</strong><small>{warning.message}</small></span>
                <ChevronRight size={15} />
              </button>
            );
          })}
        </div>
      )}
    </section>
  );
}
