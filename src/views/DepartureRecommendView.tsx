import React, { useEffect, useState } from 'react';
import { Compass, CheckCircle2 } from 'lucide-react';
import { StatusBadge } from '../components/StatusBadge';
import { api, formatDateTime, formatTime, localInputValue, type DecisionRun, type Route, type Vessel } from '../services/api';

export const DepartureRecommendView: React.FC = () => {
  const [corridor, setCorridor] = useState<Route | null>(null);
  const [vessels, setVessels] = useState<Vessel[]>([]);
  const [vesselId, setVesselId] = useState('');
  const [startAt, setStartAt] = useState(() => localInputValue(new Date(Date.now() + 30 * 60_000)));
  const [endAt, setEndAt] = useState(() => localInputValue(new Date(Date.now() + 12 * 3_600_000)));
  const [stepMinutes, setStepMinutes] = useState(30);
  const [result, setResult] = useState<DecisionRun | null>(null);
  const [running, setRunning] = useState(false);
  const [error, setError] = useState('');

  useEffect(() => {
    Promise.all([api.routes(), api.vessels(), api.latestDecision()]).then(([routeRows, vesselRows, latest]) => {
      const operationalCorridor = routeRows.find((item) => item.id === 'r1' && item.active) ?? null;
      setCorridor(operationalCorridor); setVessels(vesselRows.filter((item) => item.active));
      setVesselId((current) => current || vesselRows.find((item) => item.active)?.id || '');
      setResult(latest?.route_id === operationalCorridor?.id ? latest : null);
      if (!operationalCorridor) setError('Chưa có cấu hình hành lang Châu Đốc – Cần Thơ');
    }).catch((reason) => setError(reason instanceof Error ? reason.message : 'Không tải được cấu hình hành trình'));
  }, []);

  const selectedVessel = vessels.find((item) => item.id === vesselId);
  const best = result?.options.find((option) => option.rank === 1);

  const run = async () => {
    if (!corridor || !vesselId) return;
    setRunning(true); setError('');
    try {
      setResult(await api.recommend({ route_id: corridor.id, vessel_id: vesselId, search_start_at: new Date(startAt).toISOString(), search_end_at: new Date(endAt).toISOString(), step_minutes: stepMinutes }));
    } catch (reason) { setError(reason instanceof Error ? reason.message : 'Không chạy được đánh giá'); }
    finally { setRunning(false); }
  };

  return (
    <div className="page-container">
      <div className="page-header"><div><h2 className="page-title">Khuyến nghị khởi hành Châu Đốc – Cần Thơ</h2><p className="page-subtitle">Đánh giá mực nước dự báo tại hai trạm đầu và cuối hành lang</p></div><StatusBadge type={result?.status === 'completed' ? 'Normal' : 'Warning'} label={result?.status ?? 'Chưa chạy'} /></div>
      {error && <div className="card" style={{ color: '#B91C1C', borderColor: '#FCA5A5' }}>{error}</div>}

      <div className="card" style={{ display: 'flex', flexDirection: 'column', gap: 20 }}><h3 className="card-title">Tham số tìm kiếm</h3><div className="grid-5">
        <div className="form-group" style={{ gridColumn: 'span 2' }}><label className="form-label">Hành lang cố định</label><div className="form-input" style={{ display: 'flex', alignItems: 'center', fontWeight: 700 }}>Châu Đốc&nbsp; → &nbsp;Cần Thơ{corridor ? ` · ${corridor.distance_km} km` : ''}</div></div>
        <div className="form-group" style={{ gridColumn: 'span 2' }}><label className="form-label">Phương tiện</label><select className="form-select" value={vesselId} onChange={(event) => setVesselId(event.target.value)}>{vessels.map((vessel) => <option key={vessel.id} value={vessel.id}>{vessel.name} · tải {vessel.capacity_ton.toLocaleString('vi-VN')} t · mớn {vessel.draft_m} m</option>)}</select></div>
        <div className="form-group"><label className="form-label">Bước tìm</label><select className="form-select" value={stepMinutes} onChange={(event) => setStepMinutes(Number(event.target.value))}><option value={15}>15 phút</option><option value={30}>30 phút</option><option value={60}>60 phút</option></select></div>
      </div><div className="grid-3"><div className="form-group"><label className="form-label">Bắt đầu</label><input type="datetime-local" className="form-input" value={startAt} onChange={(event) => setStartAt(event.target.value)} /></div><div className="form-group"><label className="form-label">Kết thúc</label><input type="datetime-local" className="form-input" value={endAt} onChange={(event) => setEndAt(event.target.value)} /></div><button className="btn-primary" style={{ alignSelf: 'end' }} onClick={() => void run()} disabled={running || !corridor || !vesselId}><Compass size={18} /> {running ? 'Đang đánh giá…' : 'Phân tích thời điểm'}</button></div></div>

      <div className="recommend-banner"><div><div style={{ display: 'flex', gap: 10, alignItems: 'center' }}><span className="kpi-label" style={{ color: '#0284C7' }}>KẾT QUẢ ĐÁNH GIÁ</span><StatusBadge type={best ? 'Normal' : 'Warning'} label={best ? 'Có phương án đáp ứng cấu hình' : result?.status === 'insufficient_data' ? 'Chưa đủ cơ sở đánh giá' : result?.status ?? 'Chưa chạy'} /></div><div className="recommend-time">{formatTime(best?.departure_at)}</div><p style={{ fontSize: '.9rem' }}>Hành lang: <strong>{corridor?.name ?? 'Châu Đốc → Cần Thơ'}</strong> · Phương tiện: <strong>{selectedVessel?.name ?? '—'}</strong></p></div><div style={{ background: '#fff', border: '1px solid #BAE6FD', borderRadius: 8, padding: '16px 24px', textAlign: 'right' }}><small>DỰ TRỮ NHỎ NHẤT</small><div style={{ fontSize: '2rem', fontWeight: 800, color: best ? '#16A34A' : '#D97706' }}>{best?.minimum_safety_margin_m == null ? '—' : `${best.minimum_safety_margin_m.toFixed(2)} m`}</div><div style={{ fontSize: '.75rem' }}>{best ? 'Theo ngưỡng đã cấu hình' : 'Không khẳng định an toàn khi thiếu dữ liệu'}</div></div></div>

      <div className="grid-5"><div className="kpi-card"><span className="kpi-label">Thời gian hành trình</span><span className="kpi-value">{best ? `${Math.floor(best.duration_minutes / 60)}h ${best.duration_minutes % 60}p` : '—'}</span></div><div className="kpi-card"><span className="kpi-label">ETA</span><span className="kpi-value">{formatTime(best?.eta_at)}</span></div><div className="kpi-card"><span className="kpi-label">Phương án khả thi</span><span className="kpi-value">{result?.options.filter((item) => item.feasible).length ?? 0} / {result?.options.length ?? 0}</span></div><div className="kpi-card" style={{ gridColumn: 'span 2' }}><span className="kpi-label">Vị trí giới hạn</span><span className="kpi-value" style={{ fontSize: '1rem' }}>{best?.bottleneck_name ?? 'Chưa xác định'}</span></div></div>

      <div className="grid-3" style={{ gridTemplateColumns: '1fr 2fr' }}><div className="card"><h3 className="card-title">Giải thích kết quả</h3>{(result?.explanations.length ? result.explanations : ['Chưa có lần đánh giá nào.']).map((text, index) => <div key={index} style={{ display: 'flex', gap: 10, marginBottom: 12, fontSize: '.85rem' }}><CheckCircle2 size={18} color={best ? '#16A34A' : '#D97706'} /><span>{text}</span></div>)}</div>
        <div className="card"><h3 className="card-title">Các phương án trong cửa sổ tìm kiếm</h3><div className="table-container"><table className="tech-table"><thead><tr><th>Hạng</th><th>Khởi hành</th><th>ETA</th><th>Thời lượng</th><th>Dự trữ</th><th>Điểm giới hạn</th><th>Trạng thái</th></tr></thead><tbody>{(result?.options ?? []).map((option, index) => <tr key={`${option.departure_at}-${index}`}><td>{option.rank ? `#${option.rank}` : '—'}</td><td>{formatDateTime(option.departure_at)}</td><td>{formatDateTime(option.eta_at)}</td><td>{option.duration_minutes} phút</td><td>{option.minimum_safety_margin_m?.toFixed(2) ?? '—'}</td><td>{option.bottleneck_name ?? option.rejection_reason ?? '—'}</td><td><StatusBadge type={option.feasible ? 'Normal' : option.status === 'insufficient_data' ? 'Warning' : 'HighRisk'} label={option.status} /></td></tr>)}</tbody></table></div></div>
      </div>
    </div>
  );
};
