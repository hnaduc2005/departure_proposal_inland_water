import { Gauge, ShipWheel } from 'lucide-react';
import type { SimulationVessel } from '../../types/simulation';
import { VesselSource } from '../VesselSource';

interface VesselInfoProps {
  vessel: SimulationVessel;
}

export function VesselInfo({ vessel }: VesselInfoProps) {
  return (
    <section className="sim-panel sim-vessel-panel">
      <div className="sim-panel-heading compact"><div><span className="sim-eyebrow">Phương tiện</span><h3>{vessel.name}</h3></div><ShipWheel size={20} /></div>
      <div className="sim-spec-row"><span>Loại</span><strong>{vessel.type}</strong></div>
      <div className="sim-spec-row"><span>Kích thước</span><strong>{vessel.lengthM ?? '—'} × {vessel.widthM ?? '—'} m</strong></div>
      <div className="sim-spec-row"><span>Mớn nước</span><strong>{vessel.draftM.toFixed(2)} m</strong></div>
      <div className="sim-vessel-speed"><Gauge size={17} /><span>Dải tốc độ</span><strong>{vessel.minSpeedKmh}–{vessel.maxSpeedKmh} km/h</strong></div>
      <VesselSource url={vessel.sourceUrl} note={vessel.sourceNote} />
    </section>
  );
}
