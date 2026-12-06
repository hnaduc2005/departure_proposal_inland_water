import { useEffect, useState } from 'react';
import { Database, RefreshCw, Search } from 'lucide-react';
import { api } from '../services/api';
import type { BathymetryPoint, BathymetryStatus, NearestBedPoint } from '../types/bathymetry';
import './BathymetrySource.css';

const number = (value: number, digits = 2) => value.toLocaleString('vi-VN', { maximumFractionDigits: digits });

export function BathymetrySource() {
  const [status, setStatus] = useState<BathymetryStatus | null>(null);
  const [loading, setLoading] = useState(true);
  const [querying, setQuerying] = useState(false);
  const [error, setError] = useState('');
  const [latitude, setLatitude] = useState('10.7053');
  const [longitude, setLongitude] = useState('105.1335');
  const [radius, setRadius] = useState('200');
  const [nearest, setNearest] = useState<NearestBedPoint | null>(null);

  const load = async () => {
    setLoading(true); setError(''); setNearest(null);
    try { setStatus(await api.bathymetry()); }
    catch (reason) { setStatus(null); setError(reason instanceof Error ? reason.message : 'Không đọc được dữ liệu đáy sông'); }
    finally { setLoading(false); }
  };
  useEffect(() => {
    let active = true;
    void api.bathymetry()
      .then((value) => { if (active) setStatus(value); })
      .catch((reason: unknown) => { if (active) setError(reason instanceof Error ? reason.message : 'Không đọc được dữ liệu đáy sông'); })
      .finally(() => { if (active) setLoading(false); });
    return () => { active = false; };
  }, []);

  const search = async (event: React.FormEvent) => {
    event.preventDefault();
    setQuerying(true); setError(''); setNearest(null);
    try { setNearest(await api.nearestBedPoint(Number(latitude), Number(longitude), Number(radius))); }
    catch (reason) { setError(reason instanceof Error ? reason.message : 'Không tra cứu được điểm khảo sát'); }
    finally { setQuerying(false); }
  };

  const dataset = status?.available ? status.dataset : null;
  return <section className="card bathymetry-source" aria-labelledby="bathymetry-title" aria-busy={loading}>
    <div className="section-heading">
      <h3 className="card-title" id="bathymetry-title"><Database size={20} aria-hidden="true" /> Dữ liệu đáy sông</h3>
      <button className="btn-secondary" type="button" onClick={() => void load()} disabled={loading || querying}>
        <RefreshCw size={16} aria-hidden="true" /> {loading ? 'Đang đọc tệp…' : 'Đọc lại dữ liệu'}
      </button>
    </div>
    {error && <p className="settings-notice-error" role="alert">{error}</p>}
    {!loading && status && !status.available && <p role="status">{status.issue}</p>}
    {dataset && <>
      <p className="bathymetry-description">{dataset.name} · {dataset.file_name}</p>
      <dl className="bathymetry-facts">
        <div><dt>Điểm khảo sát hợp lệ</dt><dd>{number(dataset.valid_point_count, 0)} / {number(dataset.record_count, 0)}</dd></div>
        <div><dt>Hệ tọa độ nguồn</dt><dd>{dataset.source_crs_name} ({dataset.source_crs})</dd></div>
        <div><dt>Mốc cao độ</dt><dd>{dataset.vertical_datum}</dd></div>
        <div><dt>Năm khảo sát</dt><dd>{dataset.survey_year}</dd></div>
        <div><dt>Khoảng cao độ đáy</dt><dd>{number(dataset.min_bed_elevation_m)} đến {number(dataset.max_bed_elevation_m)} m</dd></div>
        <div><dt>Cột cao độ</dt><dd>{dataset.elevation_field}</dd></div>
      </dl>
      <p className="bathymetry-notice">Dữ liệu khảo sát lịch sử, đọc trực tiếp từ tệp trên máy chạy backend. Mô phỏng ghép điểm đo vào tuyến tham chiếu và hiển thị độ phủ. Độ sâu/UKC chỉ tính ở đoạn đủ mẫu sau khi có chuyển mốc nước được xác minh; điểm tra cứu riêng không tự dùng làm căn cứ đánh giá.</p>
      {dataset.rejected_record_count > 0 && <p role="status">Đã loại {number(dataset.rejected_record_count, 0)} bản ghi thiếu hoặc không hợp lệ.</p>}
      {status?.sample && <PointTable points={status.sample.points} caption={`${status.sample.returned_count} điểm mẫu trong ${number(status.sample.matched_count, 0)} điểm khảo sát`} />}
      <form className="bathymetry-query" onSubmit={(event) => void search(event)}>
        <h4>Tra cứu điểm khảo sát gần tọa độ</h4>
        <div className="bathymetry-query-fields">
          <label className="form-group"><span className="form-label">Vĩ độ WGS84</span>
            <input className="form-input" type="number" step="any" min="-90" max="90" required value={latitude} disabled={querying}
              onChange={(event) => { setLatitude(event.target.value); setNearest(null); }} /></label>
          <label className="form-group"><span className="form-label">Kinh độ WGS84</span>
            <input className="form-input" type="number" step="any" min="-180" max="180" required value={longitude} disabled={querying}
              onChange={(event) => { setLongitude(event.target.value); setNearest(null); }} /></label>
          <label className="form-group"><span className="form-label">Bán kính tối đa (m)</span>
            <input className="form-input" type="number" step="1" min="1" max="2000" required value={radius} disabled={querying}
              onChange={(event) => { setRadius(event.target.value); setNearest(null); }} /></label>
          <button className="btn-secondary" type="submit" disabled={querying || loading}><Search size={16} aria-hidden="true" /> {querying ? 'Đang tra cứu…' : 'Tra cứu'}</button>
        </div>
      </form>
      {nearest && <div role="status">
        {nearest.found && nearest.point ? <>
          <p>Điểm đo gần nhất cách tọa độ tra cứu {number(nearest.distance_m)} m · khảo sát năm {nearest.survey_year} · {nearest.vertical_datum}.</p>
          <PointTable points={[nearest.point]} caption="Cao độ tại điểm đo gần nhất; không phải giá trị nội suy tại tọa độ tra cứu" />
        </> : <p>Không có điểm khảo sát trong bán kính {number(nearest.radius_m)} m. Điểm gần nhất cách {number(nearest.distance_m)} m.</p>}
      </div>}
      <p className="bathymetry-description"><a href={dataset.source_url} target="_blank" rel="noreferrer">Nguồn dữ liệu khảo sát</a> · {dataset.license}</p>
    </>}
  </section>;
}

function PointTable({ points, caption }: { points: BathymetryPoint[]; caption: string }) {
  return <div className="bathymetry-table-scroll"><table className="bathymetry-table">
    <caption>{caption}</caption>
    <thead><tr><th scope="col">Bản ghi</th><th scope="col">Vĩ độ</th><th scope="col">Kinh độ</th><th scope="col">Cao độ đáy (m)</th></tr></thead>
    <tbody>{points.map((point) => <tr key={point.record_id}><td>{point.record_id + 1}</td><td>{point.latitude.toFixed(6)}</td><td>{point.longitude.toFixed(6)}</td><td>{number(point.bed_elevation_m, 3)}</td></tr>)}</tbody>
  </table></div>;
}
