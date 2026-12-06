import React, { useCallback, useEffect, useMemo, useState } from 'react';
import { ResponsiveContainer, LineChart, Line, XAxis, YAxis, Tooltip, Legend, CartesianGrid } from 'recharts';
import { Upload } from 'lucide-react';
import { StatusBadge } from '../components/StatusBadge';
import { ModelImportModal } from '../components/ModelImportModal';
import { api, formatDateTime, formatTime, type ForecastRun, type ModelVersion, type SpatialForecast, type Station } from '../services/api';

export const ForecastView: React.FC = () => {
  const [stations, setStations] = useState<Station[]>([]);
  const [forecast, setForecast] = useState<ForecastRun | null>(null);
  const [spatial, setSpatial] = useState<SpatialForecast[]>([]);
  const [models, setModels] = useState<ModelVersion[]>([]);
  const [stationId, setStationId] = useState('tc');
  const [horizon, setHorizon] = useState(24);
  const [modal, setModal] = useState<'LSTM' | 'GNN_LSTM' | null>(null);
  const [error, setError] = useState('');

  const load = useCallback(async () => {
    try {
      const [stationRows, forecastRun, modelRows] = await Promise.all([api.stations(), api.latestForecast(), api.models()]);
      const spatialRows = forecastRun ? await api.latestSpatialForecast(forecastRun.id) : [];
      const displayedStations = stationRows;
      setStations(displayedStations); setForecast(forecastRun); setSpatial(spatialRows); setModels(modelRows); setError('');
      if (!displayedStations.some((station) => station.id === stationId) && displayedStations[0]) setStationId(displayedStations[0].id);
    } catch (reason) { setError(reason instanceof Error ? reason.message : 'Không tải được dữ liệu dự báo'); }
  }, [stationId]);

  useEffect(() => { void load(); }, [load]);

  const temporalModel = models.find((model) => model.kind === 'TEMPORAL' && model.active);
  const spatialModel = models.find((model) => model.kind === 'SPATIOTEMPORAL' && model.active && model.engine !== 'lstm2_tidal_route_v1') ?? models.find((model) => model.kind === 'SPATIAL' && model.active);
  const jointModel = models.find((model) => model.kind === 'SPATIOTEMPORAL' && model.engine !== 'lstm2_tidal_route_v1');
  const activeModel = models.find((model) => model.kind === 'SPATIOTEMPORAL' && model.active && model.engine !== 'lstm2_tidal_route_v1') ?? temporalModel;
  const forecastModel = models.find((model) => model.id === forecast?.model_id);
  const selectedStation = stations.find((station) => station.id === stationId);
  const chartData = useMemo(() => {
    if (!forecast) return [];
    const end = new Date(forecast.forecast_start_at ?? forecast.values[0]?.target_at ?? forecast.generated_at).getTime() + Math.min(horizon, forecast.horizon_hours) * 3_600_000;
    return forecast.values.filter((value) => value.station_id === stationId && new Date(value.target_at).getTime() <= end).map((value) => ({ ...value, time: formatTime(value.target_at) }));
  }, [forecast, horizon, stationId]);
  const spatialAtFirstStep = useMemo(() => {
    const generatedAt = forecast ? new Date(forecast.generated_at).getTime() : 0;
    const target = spatial.find((item) => new Date(item.target_at).getTime() >= generatedAt)?.target_at ?? spatial[0]?.target_at;
    return target ? spatial.filter((item) => item.target_at === target) : [];
  }, [forecast, spatial]);

  return (
    <div className="page-container">
      <div className="page-header"><div><h2 className="page-title">Kết quả dự báo mực nước và ước lượng không gian</h2><p className="page-subtitle">Kết quả được sinh bởi pipeline backend từ dữ liệu quan trắc đã kiểm soát chất lượng</p></div><StatusBadge type={forecast?.status === 'completed' ? 'Normal' : 'Warning'} label={forecast?.status ?? 'Chưa có dự báo'} /></div>
      {error && <div className="card" style={{ color: '#B91C1C', borderColor: '#FCA5A5' }}>{error}</div>}
      <div className="card">Quan trắc và dự báo chung cho đủ 5 trạm: Tân Châu, Châu Đốc, Vàm Nao, Mỹ Thuận, Cần Thơ. Đề xuất và mô phỏng hành trình dùng lượt dự báo 2 trạm riêng.</div>

      {forecast?.unavailable_reason && <div className="card" style={{ color: '#92400E' }}>{forecast.unavailable_reason}</div>}
      {forecast && <div className="card">Lượt dự báo: <strong>{forecast.id}</strong> · Hiệu lực dữ liệu: {formatDateTime(forecast.forecast_start_at)} – {formatDateTime(forecast.forecast_end_at)}</div>}
      <div className="card" style={{ display: 'flex', flexDirection: 'column', gap: 20 }}>
        <div className="section-heading"><div><h3 className="card-title" style={{ margin: 0 }}>Dự báo chuỗi thời gian tại trạm</h3><span style={{ fontSize: '.8rem', color: 'var(--text-secondary)' }}>Model tạo kết quả: {forecast?.model_name ?? 'chưa có dự báo'} ({forecast?.engine ?? '—'}) · Model đang kích hoạt: {activeModel?.name ?? 'chưa cấu hình'} {activeModel?.version}</span></div><button className="btn-secondary" onClick={() => setModal('LSTM')}><Upload size={16} /> Import LSTM</button></div>
        <div className="grid-5" style={{ backgroundColor: '#F8FAFC', padding: 14 }}>
          <div><small>MODEL VERSION</small><div style={{ fontWeight: 700 }}>{forecast?.model_version ?? '—'}</div></div><div><small>INPUT WINDOW</small><div>{forecastModel?.input_window_steps ?? '—'} bước</div></div><div><small>HORIZON</small><div>{forecast?.horizon_hours ?? forecastModel?.forecast_horizon_steps ? `${forecast?.horizon_hours ?? ((forecastModel?.forecast_horizon_steps ?? 0) * (forecastModel?.time_step_minutes ?? 15) / 60)} giờ` : '—'}</div></div><div><small>TIME STEP</small><div>{forecastModel?.time_step_minutes ?? 15} phút</div></div><div><small>GENERATED</small><div>{formatDateTime(forecast?.generated_at)}</div></div>
        </div>
        {temporalModel?.engine === 'builtin_seasonal_trend' && <div style={{ background: '#FFF7ED', border: '1px solid #FED7AA', padding: 12, fontSize: '.82rem' }}>Hệ thống đang vận hành bằng mô hình baseline mùa vụ–xu hướng. Gói LSTM có thể đăng ký qua Model Registry, nhưng chỉ được kích hoạt sau khi cài runtime adapter tương ứng.</div>}
        <div style={{ display: 'flex', gap: 16 }}><div className="form-group"><label className="form-label">Trạm</label><select className="form-select" value={stationId} onChange={(event) => setStationId(event.target.value)}>{stations.map((station) => <option key={station.id} value={station.id}>{station.name}</option>)}</select></div><div className="form-group"><label className="form-label">Khoảng dự báo</label><select className="form-select" value={horizon} onChange={(event) => setHorizon(Number(event.target.value))}>{[6, 12, 24].filter((hours) => !forecast || hours <= forecast.horizon_hours).map((hours) => <option key={hours} value={hours}>{hours} giờ</option>)}</select></div></div>
        <div style={{ height: 310 }}>{chartData.length ? <ResponsiveContainer width="100%" height="100%"><LineChart data={chartData}><CartesianGrid strokeDasharray="3 3" stroke="#E2E8F0" /><XAxis dataKey="time" /><YAxis /><Tooltip /><Legend /><Line type="monotone" dataKey="predicted_level_m" name={`Dự báo ${selectedStation?.name ?? ''}`} stroke="#D97706" strokeWidth={2.5} dot={false} /><Line type="monotone" dataKey="lower_bound_m" name="Cận dưới" stroke="#94A3B8" strokeDasharray="4 4" dot={false} /><Line type="monotone" dataKey="upper_bound_m" name="Cận trên" stroke="#94A3B8" strokeDasharray="4 4" dot={false} /></LineChart></ResponsiveContainer> : <div className="empty-state">Chưa có dự báo của model đang kích hoạt. Cần quan trắc đủ mới theo hợp đồng model và chạy pipeline.</div>}</div>
        <div className="table-container"><table className="tech-table"><thead><tr><th>Thời gian</th><th>Dự báo</th><th>Khoảng tin cậy</th><th>Thực đo</th><th>Sai số</th></tr></thead><tbody>{chartData.slice(0, 32).map((point) => <tr key={point.target_at}><td>{formatDateTime(point.target_at)}</td><td style={{ fontWeight: 700 }}>{point.predicted_level_m.toFixed(3)} m</td><td>{point.lower_bound_m?.toFixed(3) ?? '—'} – {point.upper_bound_m?.toFixed(3) ?? '—'}</td><td>{point.actual_level_m?.toFixed(3) ?? 'Chờ đối soát'}</td><td>{point.error_m?.toFixed(3) ?? '—'}</td></tr>)}</tbody></table></div>
      </div>

      <div className="card" style={{ display: 'flex', flexDirection: 'column', gap: 18 }}>
        <div className="section-heading"><div><h3 className="card-title" style={{ margin: 0 }}>Ước lượng tại vị trí không có trạm</h3><span style={{ fontSize: '.8rem', color: 'var(--text-secondary)' }}>{spatialModel?.name ?? 'Chưa có mô hình không gian'} · {spatialModel?.engine ?? '—'}</span></div><button className="btn-secondary" onClick={() => setModal('GNN_LSTM')}><Upload size={16} /> Import GNN–LSTM</button></div>
        {jointModel && <div style={{ background: '#EFF6FF', border: '1px solid #BFDBFE', padding: 12, fontSize: '.82rem' }}>Artifact kết hợp <strong>{jointModel.name}</strong> đã được đăng ký dưới loại SPATIOTEMPORAL. {jointModel.active ? 'Model đang được chọn cho pipeline; kết quả chỉ xuất hiện khi đủ dữ liệu đầu vào hợp lệ.' : 'Runtime đã sẵn sàng; kích hoạt model trong Model Registry để dùng cho pipeline.'}</div>}
        <div className="grid-4">{spatialAtFirstStep.map((node) => <div key={node.node_key} style={{ background: '#F8FAFC', border: '1px solid var(--border-color)', padding: 14, borderRadius: 'var(--radius-sm)' }}><small>VỊ TRÍ ƯỚC LƯỢNG</small><div style={{ fontWeight: 700, margin: '6px 0' }}>{node.node_name}</div><div style={{ fontSize: '1.2rem', fontWeight: 800, color: '#0284C7' }}>{node.estimated_level_m.toFixed(2)} m</div><div style={{ fontSize: '.72rem', color: 'var(--text-muted)' }}>{node.method.startsWith('lstm2_') ? 'Chưa kiểm chứng sai số giữa tuyến' : `Tin cậy ${(node.confidence_score * 100).toFixed(0)}%`} · {formatTime(node.target_at)}</div></div>)}</div>
        {!spatialAtFirstStep.length && <div className="empty-state">Chưa có kết quả không gian; kết quả sẽ xuất hiện sau một pipeline dự báo thành công.</div>}
      </div>
      <ModelImportModal modelType={modal ?? 'LSTM'} isOpen={modal !== null} onClose={() => setModal(null)} onImported={() => void load()} />
    </div>
  );
};
