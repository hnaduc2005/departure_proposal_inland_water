import { Anchor, Droplets, MapPin, Ruler, Waves } from 'lucide-react';
import type { EvaluatedSimulationNode, SimulationSegment } from '../../types/simulation';
import { formatSimulationTime } from '../../services/simulationApi';
import { CONDITION_META } from './simulationStatus';

interface NodeInfoPanelProps {
  node: EvaluatedSimulationNode | null;
  incomingSegment?: SimulationSegment;
}

export function NodeInfoPanel({ node, incomingSegment }: NodeInfoPanelProps) {
  if (!node) {
    return <section className="sim-panel sim-selection-empty"><MapPin size={22} /><strong>Chọn một node trên mô hình</strong><span>Thông tin mực nước, UKC và thời điểm đi qua sẽ xuất hiện tại đây.</span></section>;
  }
  const meta = CONDITION_META[node.status];
  return (
    <section className="sim-panel sim-detail-panel">
      <div className="sim-panel-heading compact">
        <div><span className="sim-eyebrow">Node {String(node.sequence).padStart(2, '0')}</span><h3>{node.name}</h3></div>
        <span className={`sim-condition-pill ${meta.className}`}>{meta.label}</span>
      </div>
      {incomingSegment && <p className="sim-mock-note">Trạng thái và UKC dưới đây đánh giá cả đoạn {incomingSegment.name} trước khi đến nút này.</p>}
      <div className="sim-node-metrics">
        <div><Ruler size={15} /><span>Khoảng cách</span><strong>{node.distanceFromStartKm.toFixed(1)} km</strong></div>
        <div><MapPin size={15} /><span>Dự kiến đi qua</span><strong>{formatSimulationTime(node.arrivalTime)}</strong></div>
        <div><Droplets size={15} /><span>Mực nước dự báo</span><strong>{node.waterLevelM?.toFixed(2) ?? '—'} m</strong></div>
        <div><Waves size={15} /><span>Độ sâu đánh giá (cận dưới)</span><strong>{node.availableDepthM?.toFixed(2) ?? '—'} m</strong></div>
      </div>
      <div className="sim-clearance-strip"><span>Mớn nước <strong>{node.vesselDraftM?.toFixed(2) ?? '—'} m</strong></span><span>Squat <strong>{node.squatM?.toFixed(2) ?? '—'} m</strong></span><span><Anchor size={12} /> UKC đánh giá <strong>{node.ukcM?.toFixed(2) ?? '—'} m</strong></span></div>
      <small className="sim-mock-note">Mực nước đánh giá đoạn: {node.assessmentWaterLevelM?.toFixed(2) ?? '—'} m · đáy đánh giá: {node.assessmentBedElevationM?.toFixed(2) ?? '—'} m.</small>
      <p className="sim-condition-reason">{node.reason}</p>
      <small className="sim-mock-note">{node.bathymetrySource === 'SURVEY_POINTS' ? 'Dự báo model; điểm đáy 2018 gần tuyến tham chiếu, có kiểm tra mốc cao độ và độ phủ. Công thức squat giả định.' : 'Dự báo model; đáy luồng và công thức squat giả định.'}</small>
    </section>
  );
}
