import { AlertTriangle, ChevronRight } from 'lucide-react';
import { useMemo } from 'react';
import type { SimulationResult } from '../../types/simulation';
import { CONDITION_META } from './simulationStatus';

interface WarningPanelProps {
  result: SimulationResult;
  onSelectSegment: (segmentId: string) => void;
}

export function WarningPanel({ result, onSelectSegment }: WarningPanelProps) {
  const groups = useMemo(() => {
    const grouped = new Map<string, typeof result.warnings>();
    for (const warning of result.warnings) {
      const key = `${warning.severity}:${warning.message}`;
      grouped.set(key, [...(grouped.get(key) ?? []), warning]);
    }
    return [...grouped.values()];
  }, [result.warnings]);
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
          {groups.map((warnings) => {
            const warning = warnings[0];
            const meta = CONDITION_META[warning.severity];
            if (warnings.length > 1) return <details className="sim-warning-group" key={warning.id}>
              <summary><strong>{warning.title} · {warnings.length} đoạn</strong><small>{warning.message}</small></summary>
              {warnings.map((item) => <button key={item.id} type="button" onClick={() => onSelectSegment(item.segmentId)}>
                <i style={{ background: meta.color }} /><span>{result.segments.find((segment) => segment.id === item.segmentId)?.name ?? item.title}</span><ChevronRight size={15} />
              </button>)}
            </details>;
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
