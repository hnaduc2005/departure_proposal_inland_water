import type { SimulationResult } from '../../types/simulation';
import { CONDITION_META } from './simulationStatus';

interface SpeedProfileTableProps {
  result: SimulationResult;
  onSelectSegment: (segmentId: string) => void;
}

export function SpeedProfileTable({ result, onSelectSegment }: SpeedProfileTableProps) {
  return (
    <section className="sim-table-card">
      <div className="sim-chart-heading"><div><span className="sim-eyebrow">Calculated profile</span><h3>Bảng thông số từng Segment</h3></div><span>{result.segments.length} đoạn liên tục</span></div>
      <div className="sim-table-scroll">
        <table>
          <thead><tr><th>Segment</th><th>Length</th><th>Speed</th><th>Travel</th><th>Water</th><th>Depth</th><th>Draft</th><th>Squat</th><th>UKC</th><th>Required</th><th>Status</th></tr></thead>
          <tbody>
            {result.segments.map((segment) => {
              const meta = CONDITION_META[segment.status];
              return (
                <tr key={segment.id} onClick={() => onSelectSegment(segment.id)}>
                  <td><button type="button">S{String(segment.sequence).padStart(2, '0')}</button></td>
                  <td>{segment.lengthKm.toFixed(1)} km</td>
                  <td className={segment.speedAdjusted ? 'is-adjusted' : ''}>{segment.recommendedSpeedKmh} km/h</td>
                  <td>{segment.travelTimeMinutes.toFixed(0)} min</td>
                  <td>{segment.waterLevelM?.toFixed(2) ?? '—'} m</td>
                  <td>{segment.availableDepthM?.toFixed(2) ?? '—'} m</td>
                  <td>{segment.draftM?.toFixed(2) ?? '—'} m</td>
                  <td>{segment.squatM?.toFixed(2) ?? '—'} m</td>
                  <td>{segment.ukcM?.toFixed(2) ?? '—'} m</td>
                  <td>{segment.requiredUKCM.toFixed(2)} m</td>
                  <td><span className="sim-table-status" style={{ color: meta.color }}>{meta.label}</span></td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
    </section>
  );
}
