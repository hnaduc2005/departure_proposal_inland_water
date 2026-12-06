import { Gauge, ShipWheel, X } from 'lucide-react';
import type { Vessel } from '../../services/api';
import type { SimulationVessel } from '../../types/simulation';
import { VesselSource } from '../VesselSource';

interface VesselInfoProps {
  vessel: SimulationVessel;
  profile?: Vessel;
  speedKmh?: number;
  onClose?: () => void;
}

export function VesselInfo({ vessel, profile, speedKmh, onClose }: VesselInfoProps) {
  return (
    <section className="sim-panel sim-vessel-panel">
      <div className="sim-panel-heading compact"><div><span className="sim-eyebrow">Phương tiện</span><h3>{vessel.name}</h3></div>{onClose ? <button className="sim-icon-button" type="button" aria-label="Đóng thông tin tàu" onClick={onClose}><X size={16} /></button> : <ShipWheel size={20} />}</div>
      <div className="sim-spec-row"><span>Loại</span><strong>{vessel.type}</strong></div>
      <div className="sim-spec-row"><span>Kích thước</span><strong>{vessel.lengthM ?? '—'} × {vessel.widthM ?? '—'} m</strong></div>
      <div className="sim-spec-row"><span>Mớn nước</span><strong>{vessel.draftM.toFixed(2)} m</strong></div>
      <div className="sim-spec-row"><span>Tải trọng</span><strong>{profile?.capacity_ton ? `${profile.capacity_ton.toLocaleString('vi-VN')} tấn` : '—'}{profile?.capacity_teu ? ` · ${profile.capacity_teu} TEU` : ''}</strong></div>
      {(onClose || vessel.airDraftM) && <div className="sim-spec-row"><span>Chiều cao trên mặt nước</span><strong>{vessel.airDraftM ? `${vessel.airDraftM} m${vessel.airDraftAssumed ? ' (giả lập)' : ''}` : 'Chưa có dữ liệu'}</strong></div>}
      <div className="sim-vessel-speed"><Gauge size={17} /><span>{speedKmh === undefined ? 'Dải tốc độ' : 'Tốc độ mô phỏng'}</span><strong>{speedKmh === undefined ? `${vessel.minSpeedKmh}–${vessel.maxSpeedKmh}` : speedKmh.toFixed(1)} km/h</strong></div>
      {(!vessel.widthM || !vessel.lengthM) && <p className="sim-technical-note">Mô hình tàu dùng kích thước minh họa ở trường còn thiếu.</p>}
      <VesselSource url={vessel.sourceUrl} note={vessel.sourceNote} />
    </section>
  );
}
