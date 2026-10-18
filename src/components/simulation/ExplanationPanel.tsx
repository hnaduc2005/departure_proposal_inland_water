import { ArrowRight, Info } from 'lucide-react';
import type { SimulationSegment } from '../../types/simulation';

interface ExplanationPanelProps {
  segment: SimulationSegment | null;
}

export function ExplanationPanel({ segment }: ExplanationPanelProps) {
  if (!segment) return null;
  return (
    <section className="sim-explanation-card">
      <div className="sim-chart-heading">
        <div><span className="sim-eyebrow">Engineering explanation</span><h3>Giải thích điều chỉnh · {segment.name}</h3></div>
        <Info size={20} />
      </div>
      <div className="sim-explanation-flow">
        <div><span>Tốc độ ban đầu</span><strong>{segment.initialSpeedKmh} km/h</strong><small>Squat {segment.initialSquatM?.toFixed(2) ?? '—'} m · UKC {segment.initialUKCM?.toFixed(2) ?? '—'} m</small></div>
        <ArrowRight size={20} />
        <div className="is-recommended"><span>Tốc độ đề xuất</span><strong>{segment.recommendedSpeedKmh} km/h</strong><small>Squat {segment.squatM?.toFixed(2) ?? '—'} m · UKC {segment.ukcM?.toFixed(2) ?? '—'} m</small></div>
        <div className="sim-time-impact"><span>Ảnh hưởng thời gian</span><strong>+{segment.timeIncreaseMinutes.toFixed(1)} phút</strong><small>Arrival downstream và ETA đã được tính lại.</small></div>
      </div>
      <p>{segment.reason} Đây là tốc độ đề xuất theo kịch bản mô phỏng, không phải chỉ dẫn khai thác thực tế.</p>
    </section>
  );
}
