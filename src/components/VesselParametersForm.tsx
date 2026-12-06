import type { SimulationVessel } from '../types/simulation';
import { vesselParametersDraft, type VesselParametersDraft } from '../services/vesselParameters';
import './VesselParametersForm.css';

const fields = [
  { key: 'lengthM', label: 'Chiều dài tàu (m)', max: undefined },
  { key: 'widthM', label: 'Chiều rộng tàu (m)', max: undefined },
  { key: 'draftM', label: 'Mớn nước tàu (m)', max: 20 },
  { key: 'speedKmh', label: 'Tốc độ khai thác (km/h)', max: 100 },
  { key: 'airDraftM', label: 'Chiều cao trên mặt nước (m, tùy chọn)', max: undefined },
] as const;

export function VesselParametersForm({ vessel, value, onChange, disabled = false }: {
  vessel?: SimulationVessel;
  value: VesselParametersDraft | null;
  onChange: (value: VesselParametersDraft | null) => void;
  disabled?: boolean;
}) {
  return <fieldset className="vessel-parameters" disabled={disabled}>
    <legend>Thông số tàu</legend>
    <label className="vessel-parameters-toggle"><input type="checkbox" checked={value !== null} disabled={!vessel}
      onChange={event => onChange(event.target.checked && vessel ? vesselParametersDraft(vessel) : null)} />
      Nhập thông số tàu cho hành trình
    </label>
    {value ? <>
      <div className="vessel-parameters-fields">{fields.map(({ key, label, max }) => <label className="form-group" key={key}>
        <span className="form-label">{label}</span><input className="form-input" type="number" min="0.01" max={max} step="any"
          required={key !== 'airDraftM'} value={value[key]} onChange={event => onChange({ ...value, [key]: event.target.value })} />
      </label>)}</div>
      <p>Chiều cao tính từ mặt nước đến điểm cao nhất của tàu hoặc hàng. Để trống để dùng chiều cao giả lập khi kiểm tra cầu.</p>
    </> : <p>Dùng hồ sơ phương tiện đã chọn{vessel ? `: dài ${vessel.lengthM ?? '—'} m · rộng ${vessel.widthM ?? '—'} m · mớn ${vessel.draftM} m · tốc độ ${vessel.speedKmh} km/h` : ''}.</p>}
  </fieldset>;
}
