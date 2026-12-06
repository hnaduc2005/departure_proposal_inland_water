import { ArrowDown, ArrowRight, Clock3, Gauge, Route } from 'lucide-react';
import type { SimulationNodeDefinition, SimulationSegment } from '../../types/simulation';
import { CONDITION_META } from './simulationStatus';
import { formatDateTime } from '../../services/api';

interface SegmentInfoPanelProps {
  segment: SimulationSegment | null;
  nodes: SimulationNodeDefinition[];
  playbackWaterM: number | null;
}

export function SegmentInfoPanel({ segment, nodes, playbackWaterM }: SegmentInfoPanelProps) {
  if (!segment) return null;
  const start = nodes.find((node) => node.id === segment.startNodeId);
  const end = nodes.find((node) => node.id === segment.endNodeId);
  const meta = CONDITION_META[segment.status];
  return (
    <section className="sim-panel sim-detail-panel sim-segment-panel">
      <div className="sim-panel-heading compact">
        <div><span className="sim-eyebrow">Segment {String(segment.sequence).padStart(2, '0')}</span><h3>{segment.name}</h3></div>
        <span className={`sim-condition-pill ${meta.className}`}>{meta.label}</span>
      </div>
      <div className="sim-segment-direction"><span>{start?.name ?? segment.startNodeId}</span><ArrowRight size={16} /><span>{end?.name ?? segment.endNodeId}</span></div>
      <div className="sim-segment-stats">
        <div><span>Chiều dài</span><strong>{segment.lengthKm.toFixed(1)} km</strong></div>
        <div><Clock3 size={15} /><span>Di chuyển</span><strong>{Math.round(segment.travelTimeMinutes)} phút</strong></div>
        <div><Gauge size={15} /><span>Tốc độ đề xuất</span><strong>{segment.recommendedSpeedKmh} km/h</strong></div>
      </div>
      <div className="sim-segment-engine-grid">
        <span>Mực nước giữa đoạn lúc đang xem <strong>{playbackWaterM?.toFixed(2) ?? '—'} m</strong></span>
        <span>Mực nước khi đánh giá <strong>{segment.waterLevelM?.toFixed(2) ?? '—'} m</strong></span>
        <span>Độ sâu đánh giá (cận dưới) <strong>{segment.availableDepthM?.toFixed(2) ?? '—'} m</strong></span>
        <span>Mớn nước <strong>{segment.draftM?.toFixed(2) ?? '—'} m</strong></span>
        <span>Squat <strong>{segment.squatM?.toFixed(2) ?? '—'} m</strong></span>
        <span>UKC <strong>{segment.ukcM?.toFixed(2) ?? '—'} m</strong></span>
        <span>UKC yêu cầu <strong>{segment.requiredUKCM.toFixed(2)} m</strong></span>
        {segment.bathymetrySource === 'SURVEY_POINTS' && <span>Độ phủ mẫu đáy<strong>{segment.coveragePercent?.toFixed(1) ?? '0'}%</strong></span>}
        <span>Vận tốc dòng chảy<strong>Chưa có dữ liệu</strong></span>
        <span>Tĩnh không<strong>Chưa có dữ liệu</strong></span>
      </div>
      {segment.speedAdjusted && (
        <div className="sim-adjustment-strip">
          <span>{segment.initialSpeedKmh} km/h</span><ArrowDown size={14} /><strong>{segment.recommendedSpeedKmh} km/h</strong>
          <small>+{segment.timeIncreaseMinutes.toFixed(1)} phút</small>
        </div>
      )}
      <p className="sim-condition-reason">{segment.reason}</p>
      <p className="sim-technical-note"><Route size={13} /> Đánh giá khi tàu qua đoạn, đến {formatDateTime(segment.arrivalTime)}.</p>
    </section>
  );
}
