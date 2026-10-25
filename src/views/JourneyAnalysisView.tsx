import React, { useEffect, useState } from 'react';
import { Navigation } from 'lucide-react';
import { StatusBadge } from '../components/StatusBadge';
import { VesselSource } from '../components/VesselSource';
import { openJourneySimulation } from '../services/journeyNavigation';
import { api, decisionStatusLabel, formatDateTime, formatTime, localInputValue, type DecisionOption, type ForecastRun, type Route, type Vessel } from '../services/api';

export const JourneyAnalysisView: React.FC = () => {
  const [forecast, setForecast] = useState<ForecastRun | null>(null);
  const [sourceRunId, setSourceRunId] = useState<string | null>(null);
  const [routes, setRoutes] = useState<Route[]>([]);
  const [vessels, setVessels] = useState<Vessel[]>([]);
  const [routeId, setRouteId] = useState('');
  const [vesselId, setVesselId] = useState('');
  const [departureAt, setDepartureAt] = useState(() => localInputValue(new Date(Date.now() + 30 * 60_000)));
  const [option, setOption] = useState<DecisionOption | null>(null);
  const [status, setStatus] = useState('Chưa chạy');
  const [error, setError] = useState('');
  const [running, setRunning] = useState(false);

  useEffect(() => {
    Promise.all([api.routes(), api.vessels(), api.latestForecast()]).then(([routeRows, vesselRows, forecastRun]) => {
      setForecast(forecastRun);
      const activeRoutes = routeRows.filter((item) => item.active); const activeVessels = vesselRows.filter((item) => item.active);
      setRoutes(activeRoutes); setVessels(activeVessels); setRouteId(activeRoutes[0]?.id ?? ''); setVesselId(activeVessels[0]?.id ?? '');
    }).catch((reason) => setError(reason instanceof Error ? reason.message : 'Không tải được dữ liệu'));
  }, []);

  const clearResult = () => { setOption(null); setSourceRunId(null); setStatus('Chưa chạy'); };

  const route = routes.find((item) => item.id === routeId);
  const vessel = vessels.find((item) => item.id === vesselId);

  const run = async () => {
    if (!routeId || !vesselId) return;
    setRunning(true); setError('');
    try {
      const start = new Date(departureAt);
      const result = await api.recommend({ route_id: routeId, vessel_id: vesselId, search_start_at: start.toISOString(), search_end_at: new Date(start.getTime() + 60_000).toISOString(), step_minutes: 240 });
      setForecast(result.forecast); setStatus(result.status); setSourceRunId(result.forecast_run_id); setOption(result.options[0] ?? null);
      if (result.status === 'insufficient_data') setError(result.options[0]?.rejection_reason ?? 'Chưa đủ dữ liệu để đánh giá.');
    } catch (reason) { setError(reason instanceof Error ? reason.message : 'Không chạy được phân tích'); }
    finally { setRunning(false); }
  };

  return (
    <div className="page-container">
      <div className="page-header"><div><h2 className="page-title">Phân tích hành trình phương tiện</h2><p className="page-subtitle">Kiểm tra điều kiện tại đúng thời điểm đến từng waypoint bằng dự báo mới nhất</p></div><StatusBadge type={option?.status ?? 'Warning'} label={decisionStatusLabel(option?.status ?? status)} /></div>
      <div className="card">{forecast?.mode === 'HISTORICAL' ? 'Tái dựng lịch sử bằng model hiện tại' : 'Nguồn dự báo'}: {forecast?.model_name ?? 'Chưa có dự báo của model đang kích hoạt'} {forecast?.model_version} · Lượt: {sourceRunId ?? forecast?.id ?? '—'}<p>Đáy luồng và giới hạn tốc độ giả định; dùng cùng cách tính squat, UKC và ETA với mô phỏng.</p>{forecast?.unavailable_reason && <p>{forecast.unavailable_reason}</p>}</div>
      <VesselSource url={vessel?.source_url} note={vessel?.source_note} />
      {error && <div className="card" style={{ color: '#B91C1C', borderColor: '#FCA5A5' }}>{error}</div>}
      {option && sourceRunId && <button className="btn-secondary" onClick={() => openJourneySimulation({ routeId, vesselId, departureTime: option.departure_at, forecastRunId: sourceRunId, contextVersion: option.checks[0]?.context_version ?? undefined, requiredUKC: option.checks[0]?.required_ukc_m ?? vessel?.minimum_under_keel_clearance_m ?? 0.3 })}>Mở hành trình này trong mô phỏng</button>}
      <div className="card" style={{ display: 'flex', flexDirection: 'column', gap: 20 }}><h3 className="card-title">Thông số hành trình và phương tiện</h3><div className="grid-3"><div className="form-group"><label className="form-label">Tuyến</label><select className="form-select" disabled={running} value={routeId} onChange={(event) => { setRouteId(event.target.value); clearResult(); }}>{routes.map((item) => <option key={item.id} value={item.id}>{item.name}</option>)}</select></div><div className="form-group"><label className="form-label">Phương tiện</label><select className="form-select" disabled={running} value={vesselId} onChange={(event) => { setVesselId(event.target.value); clearResult(); }}>{vessels.map((item) => <option key={item.id} value={item.id}>{item.name}</option>)}</select></div><div className="form-group"><label className="form-label">Thời điểm khởi hành</label><input type="datetime-local" className="form-input" disabled={running} value={departureAt} onChange={(event) => { setDepartureAt(event.target.value); clearResult(); }} /></div></div>
        {vessel && <div className="grid-4" style={{ background: '#F8FAFC', padding: 14 }}><div><small>LOẠI TÀU</small><div>{vessel.vessel_type}</div></div><div><small>TẢI TRỌNG</small><div>{vessel.capacity_ton.toLocaleString('vi-VN')} tấn</div></div><div><small>MỚN NƯỚC</small><div>{vessel.draft_m} m</div></div><div><small>TỐC ĐỘ</small><div>{vessel.speed_kmh} km/h</div></div></div>}
        <button className="btn-primary" style={{ alignSelf: 'flex-end' }} onClick={() => void run()} disabled={running}><Navigation size={16} /> {running ? 'Đang phân tích…' : 'Chạy phân tích hành trình'}</button>
      </div>

      <div className="grid-3 grid-sidebar"><div className="card"><h3 className="card-title">Tiến trình qua các vị trí</h3><div className="timeline">{(option?.checks ?? route?.waypoints.map((point) => ({ waypoint: point.name, arrival_at: '', status: 'pending', predicted_level_m: null, assessment_level_m: null, required_level_m: null, safety_margin_m: null, reason: null })) ?? []).map((check, index, rows) => <div key={`${check.waypoint}-${index}`} className="timeline-item">{index < rows.length - 1 && <div className="timeline-line" />}<div className="timeline-marker">{index + 1}</div><div className="timeline-content"><div style={{ display: 'flex', justifyContent: 'space-between' }}><strong>{check.waypoint}</strong><span style={{ color: '#0284C7' }}>{check.arrival_at ? formatTime(check.arrival_at) : '—'}</span></div><div style={{ fontSize: '.78rem', color: 'var(--text-secondary)', margin: '5px 0' }}>Dự báo: {check.predicted_level_m?.toFixed(2) ?? '—'} m · cận dưới đánh giá đoạn: {check.assessment_level_m?.toFixed(2) ?? '—'} m</div><StatusBadge type={check.status === 'sufficient' ? 'Normal' : check.status === 'failed' ? 'HighRisk' : 'Warning'} label={decisionStatusLabel(check.status)} /></div></div>)}</div></div>
        <div className="card"><h3 className="card-title">Chi tiết kiểm tra theo waypoint</h3><p>Ngưỡng mực nước phụ thuộc cao độ đáy, mớn nước, squat và UKC yêu cầu. Đạt UKC nhưng dự trữ dưới 0,15 m hoặc cần giảm tốc sẽ có cảnh báo.</p><div className="table-container"><table className="tech-table"><thead><tr><th>Vị trí</th><th>Thời điểm qua</th><th>Dự báo tại nút</th><th>Mực nước đánh giá đoạn (cận dưới)</th><th>Ngưỡng mực nước yêu cầu (m)</th><th>UKC / yêu cầu (m)</th><th>Dự trữ</th><th>Cơ sở</th><th>Kết quả</th><th>Giải thích</th></tr></thead><tbody>{(option?.checks ?? []).map((check, index) => <tr key={`${check.waypoint}-${index}`}><td style={{ fontWeight: 600 }}>{check.waypoint}</td><td>{formatDateTime(check.arrival_at)}</td><td>{check.predicted_level_m?.toFixed(3) ?? '—'}</td><td>{check.assessment_level_m?.toFixed(3) ?? '—'}</td><td>{check.required_level_m?.toFixed(3) ?? '—'}</td><td>{check.ukc_m?.toFixed(3) ?? '—'} / {check.required_ukc_m?.toFixed(2) ?? '—'}</td><td>{check.safety_margin_m?.toFixed(3) ?? '—'}</td><td>{check.constraint_basis === 'assumed_route' ? 'Luồng tuyến giả định' : check.constraint_basis ?? '—'}</td><td><StatusBadge type={check.status === 'sufficient' ? 'Normal' : check.status === 'failed' ? 'HighRisk' : 'Warning'} label={decisionStatusLabel(check.status)} /></td><td>{check.reason ?? 'Đạt ngưỡng đã cấu hình'}</td></tr>)}</tbody></table>{!option && <div className="empty-state">Chạy phân tích để nhận kết quả từ backend.</div>}</div></div>
      </div>
    </div>
  );
};
