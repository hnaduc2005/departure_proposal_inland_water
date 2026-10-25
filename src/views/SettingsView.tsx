import React, { useCallback, useEffect, useState } from 'react';
import { Play, Plus, Save, Trash2 } from 'lucide-react';
import { StatusBadge } from '../components/StatusBadge';
import { VesselSource } from '../components/VesselSource';
import { api, type Provider, type ProviderPayload, type Route, type Station, type SystemSettings, type Vessel, type VesselPayload } from '../services/api';

const emptyProvider: ProviderPayload = {
  name: '', enabled: false, fixed_station_id: null, url: '', method: 'GET', response_format: 'json', records_path: '', station_code_field: 'station_code', timestamp_field: 'timestamp', water_level_field: 'water_level', timestamp_format: null, source_timezone: 'Asia/Ho_Chi_Minh', water_level_unit: 'm', query_params: {}, headers: {}, station_mapping: {}, auth_header_name: null, auth_env_var: null, timeout_seconds: 20, verify_tls: true,
};
const emptyVessel: VesselPayload = { name: '', vessel_type: '', capacity_ton: 1000, capacity_teu: null, draft_m: 2, speed_kmh: 12, length_m: null, width_m: null, minimum_under_keel_clearance_m: 0.3, configuration_basis: 'operator_input', source_url: null, source_note: null, active: true };

export const SettingsView: React.FC = () => {
  const [settings, setSettings] = useState<SystemSettings | null>(null);
  const [providers, setProviders] = useState<Provider[]>([]);
  const [stations, setStations] = useState<Station[]>([]);
  const [providerId, setProviderId] = useState<string | null>(null);
  const [providerForm, setProviderForm] = useState<ProviderPayload>(emptyProvider);
  const [queryText, setQueryText] = useState('{}');
  const [headersText, setHeadersText] = useState('{}');
  const [mappingText, setMappingText] = useState('{}');
  const [vessels, setVessels] = useState<Vessel[]>([]);
  const [vesselId, setVesselId] = useState<string | null>(null);
  const [vesselForm, setVesselForm] = useState<VesselPayload>(emptyVessel);
  const [routes, setRoutes] = useState<Route[]>([]);
  const [routeDraft, setRouteDraft] = useState<Route | null>(null);
  const [message, setMessage] = useState('');
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);

  const load = useCallback(async () => {
    try {
      const [settingsRow, providerRows, stationRows, vesselRows, routeRows] = await Promise.all([api.settings(), api.providers(), api.stations(), api.vessels(), api.routes()]);
      setSettings(settingsRow); setProviders(providerRows); setStations(stationRows); setVessels(vesselRows); setRoutes(routeRows);
      setRouteDraft((current) => routeRows.find((item) => item.id === current?.id) ?? routeRows[0] ?? null);
      setError('');
    } catch (reason) { setError(reason instanceof Error ? reason.message : 'Không tải được cấu hình'); }
  }, []);
  useEffect(() => { void load(); }, [load]);

  const notify = (text: string) => { setMessage(text); window.setTimeout(() => setMessage(''), 3000); };
  const selectProvider = (id: string) => {
    if (!id) { setProviderId(null); setProviderForm(emptyProvider); setQueryText('{}'); setHeadersText('{}'); setMappingText('{}'); return; }
    const row = providers.find((item) => item.id === id); if (!row) return;
    setProviderId(id); setProviderForm(row); setQueryText(JSON.stringify(row.query_params, null, 2)); setHeadersText(JSON.stringify(row.headers, null, 2)); setMappingText(JSON.stringify(row.station_mapping, null, 2));
  };

  const saveSettings = async () => {
    if (!settings) return; setBusy(true); setError('');
    try { const { id: _id, updated_at: _updated, ...payload } = settings; setSettings(await api.updateSettings(payload)); notify('Đã lưu tham số pipeline'); }
    catch (reason) { setError(reason instanceof Error ? reason.message : 'Không lưu được'); }
    finally { setBusy(false); }
  };

  const saveProvider = async () => {
    setBusy(true); setError('');
    try {
      const payload = { ...providerForm, query_params: JSON.parse(queryText), headers: JSON.parse(headersText), station_mapping: JSON.parse(mappingText), auth_header_name: providerForm.auth_header_name || null, auth_env_var: providerForm.auth_env_var || null };
      const saved = providerId ? await api.updateProvider(providerId, payload) : await api.createProvider(payload);
      setProviderId(saved.id); setProviderForm(saved); setQueryText(JSON.stringify(saved.query_params, null, 2)); setHeadersText(JSON.stringify(saved.headers, null, 2)); setMappingText(JSON.stringify(saved.station_mapping, null, 2));
      await load(); notify('Đã lưu cấu hình nguồn API');
    } catch (reason) { setError(reason instanceof Error ? reason.message : 'JSON cấu hình không hợp lệ'); }
    finally { setBusy(false); }
  };

  const testProvider = async () => {
    if (!providerId) { setError('Hãy lưu nguồn API trước khi kiểm thử'); return; }
    setBusy(true); try { const result = await api.testProvider(providerId); if (result.success) { const latest = result.latest_observed_at ? new Date(result.latest_observed_at).toLocaleString('vi-VN') : 'không xác định'; const freshness = result.source_fresh === false ? ' · dữ liệu nguồn đã cũ' : ''; notify(`API hợp lệ: ${result.valid_records}/${result.received_records} bản ghi đọc được · mới nhất: ${latest}${freshness}`); } else setError(result.error ?? 'API không hợp lệ'); await load(); }
    catch (reason) { setError(reason instanceof Error ? reason.message : 'Không kiểm thử được API'); }
    finally { setBusy(false); }
  };

  const saveVessel = async () => {
    setBusy(true); setError('');
    try { const saved = vesselId ? await api.updateVessel(vesselId, vesselForm) : await api.createVessel(vesselForm); await load(); setVesselId(saved.id); setVesselForm(saved); notify('Đã lưu cấu hình phương tiện'); }
    catch (reason) { setError(reason instanceof Error ? reason.message : 'Không lưu được phương tiện'); }
    finally { setBusy(false); }
  };

  const selectVessel = (id: string) => {
    if (!id) { setVesselId(null); setVesselForm(emptyVessel); return; }
    const row = vessels.find((item) => item.id === id); if (row) { setVesselId(id); setVesselForm(row); }
  };

  const saveRoute = async () => {
    if (!routeDraft) return; setBusy(true); setError('');
    try {
      const payload = { name: routeDraft.name, origin: routeDraft.origin, destination: routeDraft.destination, distance_km: routeDraft.distance_km, active: routeDraft.active, waypoints: routeDraft.waypoints.map(({ id: _id, ...waypoint }) => waypoint) };
      const saved = await api.updateRoute(routeDraft.id, payload); setRouteDraft(saved); await load(); notify('Đã lưu ngưỡng khai thác tuyến');
    } catch (reason) { setError(reason instanceof Error ? reason.message : 'Không lưu được tuyến'); }
    finally { setBusy(false); }
  };

  return (
    <div className="page-container">
      <div className="page-header"><div><h2 className="page-title">Cấu hình hệ thống vận hành</h2><p className="page-subtitle">Nguồn API mực nước, pipeline 15 phút, phương tiện và ngưỡng khai thác tuyến</p></div><StatusBadge type="Normal" label="Backend configuration" /></div>
      {message && <div className="card" style={{ color: '#15803D', borderColor: '#86EFAC' }}>{message}</div>}{error && <div className="card" style={{ color: '#B91C1C', borderColor: '#FCA5A5' }}>{error}</div>}

      {settings && <div className="card" style={{ display: 'flex', flexDirection: 'column', gap: 16 }}><h3 className="card-title">Pipeline và kiểm soát chất lượng dữ liệu</h3><div className="grid-5">
        <NumberField label="Chu kỳ cập nhật (phút)" value={settings.update_interval_minutes} onChange={(value) => setSettings({ ...settings, update_interval_minutes: value })} />
        <NumberField label="Cửa sổ đầu vào (giờ)" value={settings.input_window_hours} onChange={(value) => setSettings({ ...settings, input_window_hours: value })} />
        <NumberField label="Horizon dự báo (giờ)" value={settings.forecast_horizon_hours} onChange={(value) => setSettings({ ...settings, forecast_horizon_hours: value })} />
        <NumberField label="Khoảng trống nội suy (phút)" value={settings.short_gap_limit_minutes} onChange={(value) => setSettings({ ...settings, short_gap_limit_minutes: value })} />
        <NumberField label="Dự trữ an toàn mặc định (m)" value={settings.safety_margin_m} step={0.05} onChange={(value) => setSettings({ ...settings, safety_margin_m: value })} />
        <NumberField label="Mực nước hợp lý tối thiểu" value={settings.minimum_plausible_level_m} step={0.1} onChange={(value) => setSettings({ ...settings, minimum_plausible_level_m: value })} />
        <NumberField label="Mực nước hợp lý tối đa" value={settings.maximum_plausible_level_m} step={0.1} onChange={(value) => setSettings({ ...settings, maximum_plausible_level_m: value })} />
        <NumberField label="Confidence level" value={settings.confidence_level} step={0.01} onChange={(value) => setSettings({ ...settings, confidence_level: value })} />
        <NumberField label="Trọng số rủi ro" value={settings.risk_weight} step={0.1} onChange={(value) => setSettings({ ...settings, risk_weight: value })} />
        <NumberField label="Trọng số chờ" value={settings.waiting_time_weight} step={0.1} onChange={(value) => setSettings({ ...settings, waiting_time_weight: value })} />
      </div><button className="btn-primary" style={{ alignSelf: 'flex-end' }} disabled={busy} onClick={() => void saveSettings()}><Save size={16} /> Lưu tham số pipeline</button></div>}

      <div className="card" style={{ display: 'flex', flexDirection: 'column', gap: 16 }}><div className="section-heading"><div><h3 className="card-title" style={{ margin: 0 }}>Nguồn API mực nước</h3><p style={{ fontSize: '.8rem', color: 'var(--text-secondary)' }}>Adapter hỗ trợ JSON/CSV và ánh xạ linh hoạt tên trường. Bí mật chỉ đọc từ biến môi trường backend, không lưu token vào CSDL.</p></div><button className="btn-secondary" onClick={() => selectProvider('')}><Plus size={16} /> Nguồn mới</button></div>
        <div className="form-group"><label className="form-label">Cấu hình đã lưu</label><select className="form-select" value={providerId ?? ''} onChange={(event) => selectProvider(event.target.value)}><option value="">— Tạo nguồn mới —</option>{providers.map((provider) => <option key={provider.id} value={provider.id}>{provider.name} · {provider.enabled ? 'bật' : 'tắt'} · {provider.last_test_status ?? 'chưa test'}</option>)}</select></div>
        <div className="grid-4"><TextField label="Tên nguồn" value={providerForm.name} onChange={(value) => setProviderForm({ ...providerForm, name: value })} /><TextField label="URL endpoint" value={providerForm.url} onChange={(value) => setProviderForm({ ...providerForm, url: value })} /><SelectField label="Method" value={providerForm.method} options={['GET', 'POST']} onChange={(value) => setProviderForm({ ...providerForm, method: value as 'GET' | 'POST' })} /><SelectField label="Định dạng" value={providerForm.response_format} options={['json', 'csv']} onChange={(value) => setProviderForm({ ...providerForm, response_format: value as 'json' | 'csv' })} />
          <div className="form-group"><label className="form-label">Trạm cố định</label><select className="form-select" value={providerForm.fixed_station_id ?? ''} onChange={(event) => setProviderForm({ ...providerForm, fixed_station_id: event.target.value || null })}><option value="">— Không cố định —</option>{stations.map((station) => <option key={station.id} value={station.id}>{station.name} ({station.code})</option>)}</select></div>
          <TextField label="Đường dẫn mảng records" value={providerForm.records_path} onChange={(value) => setProviderForm({ ...providerForm, records_path: value })} /><TextField label="Trường mã trạm" value={providerForm.station_code_field} onChange={(value) => setProviderForm({ ...providerForm, station_code_field: value })} /><TextField label="Trường thời gian" value={providerForm.timestamp_field} onChange={(value) => setProviderForm({ ...providerForm, timestamp_field: value })} /><TextField label="Trường mực nước" value={providerForm.water_level_field} onChange={(value) => setProviderForm({ ...providerForm, water_level_field: value })} />
          <SelectField label="Đơn vị nguồn" value={providerForm.water_level_unit} options={['m', 'cm', 'mm']} onChange={(value) => setProviderForm({ ...providerForm, water_level_unit: value as 'm' | 'cm' | 'mm' })} /><TextField label="Timezone nguồn" value={providerForm.source_timezone} onChange={(value) => setProviderForm({ ...providerForm, source_timezone: value })} /><TextField label="Tên header xác thực" value={providerForm.auth_header_name ?? ''} onChange={(value) => setProviderForm({ ...providerForm, auth_header_name: value || null })} /><TextField label="Tên biến môi trường token" value={providerForm.auth_env_var ?? ''} onChange={(value) => setProviderForm({ ...providerForm, auth_env_var: value || null })} />
          <TextField label="Định dạng thời gian (tùy chọn)" value={providerForm.timestamp_format ?? ''} onChange={(value) => setProviderForm({ ...providerForm, timestamp_format: value || null })} /><NumberField label="Timeout (giây)" value={providerForm.timeout_seconds} onChange={(value) => setProviderForm({ ...providerForm, timeout_seconds: value })} />
        </div>
        <div className="grid-3"><JsonField label="Query params (JSON)" value={queryText} onChange={setQueryText} /><JsonField label="Headers công khai (JSON)" value={headersText} onChange={setHeadersText} /><JsonField label='Ánh xạ mã nguồn → station_id' value={mappingText} onChange={setMappingText} /></div>
        <div style={{ display: 'flex', gap: 24 }}><label style={{ fontSize: '.85rem' }}><input type="checkbox" checked={providerForm.enabled} onChange={(event) => setProviderForm({ ...providerForm, enabled: event.target.checked })} /> Kích hoạt nguồn này trong pipeline tự động</label><label style={{ fontSize: '.85rem' }}><input type="checkbox" checked={providerForm.verify_tls} onChange={(event) => setProviderForm({ ...providerForm, verify_tls: event.target.checked })} /> Xác minh chứng chỉ TLS</label></div>
        <div className="button-row">{providerId && <button className="btn-secondary" onClick={() => void testProvider()} disabled={busy}><Play size={16} /> Kiểm thử kết nối</button>}{providerId && <button className="btn-secondary" onClick={async () => { await api.deleteProvider(providerId); selectProvider(''); await load(); notify('Đã tắt nguồn API và giữ nguyên lịch sử dữ liệu'); }}><Trash2 size={16} /> Tắt nguồn</button>}<button className="btn-primary" onClick={() => void saveProvider()} disabled={busy}><Save size={16} /> Lưu nguồn API</button></div>
      </div>

      <div className="card" style={{ display: 'flex', flexDirection: 'column', gap: 16 }}><div className="section-heading"><h3 className="card-title">Cấu hình phương tiện</h3><button className="btn-secondary" onClick={() => selectVessel('')}><Plus size={16} /> Phương tiện mới</button></div><div className="form-group"><label className="form-label">Phương tiện đã lưu</label><select className="form-select" value={vesselId ?? ''} onChange={(event) => selectVessel(event.target.value)}><option value="">— Tạo phương tiện mới —</option>{vessels.map((vessel) => <option key={vessel.id} value={vessel.id}>{vessel.name} · {vessel.active ? 'đang dùng' : 'ngừng dùng'}</option>)}</select></div>
        <VesselSource url={vesselForm.source_url} note={vesselForm.source_note} />
        <div className="grid-4"><TextField label="Tên phương tiện" value={vesselForm.name} onChange={(value) => setVesselForm({ ...vesselForm, name: value })} /><TextField label="Loại phương tiện" value={vesselForm.vessel_type} onChange={(value) => setVesselForm({ ...vesselForm, vessel_type: value })} /><NumberField label="Tải trọng/DWT (tấn)" value={vesselForm.capacity_ton} onChange={(value) => setVesselForm({ ...vesselForm, capacity_ton: value })} /><NumberField label="Sức chở (TEU)" value={vesselForm.capacity_teu ?? 0} onChange={(value) => setVesselForm({ ...vesselForm, capacity_teu: value || null })} /><NumberField label="Mớn nước (m)" value={vesselForm.draft_m} step={0.1} onChange={(value) => setVesselForm({ ...vesselForm, draft_m: value })} /><NumberField label="Tốc độ (km/h)" value={vesselForm.speed_kmh} step={0.5} onChange={(value) => setVesselForm({ ...vesselForm, speed_kmh: value })} /><NumberField label="UKC tối thiểu (m)" value={vesselForm.minimum_under_keel_clearance_m ?? 0} step={0.05} onChange={(value) => setVesselForm({ ...vesselForm, minimum_under_keel_clearance_m: value })} /><NumberField label="Chiều dài (m)" value={vesselForm.length_m ?? 0} step={0.1} onChange={(value) => setVesselForm({ ...vesselForm, length_m: value || null })} /><NumberField label="Chiều rộng (m)" value={vesselForm.width_m ?? 0} step={0.1} onChange={(value) => setVesselForm({ ...vesselForm, width_m: value || null })} /><SelectField label="Cơ sở cấu hình" value={vesselForm.configuration_basis} options={['operator_input', 'published_reference']} onChange={(value) => setVesselForm({ ...vesselForm, configuration_basis: value as VesselPayload['configuration_basis'] })} /><TextField label="URL nguồn" value={vesselForm.source_url ?? ''} onChange={(value) => setVesselForm({ ...vesselForm, source_url: value || null })} /><TextField label="Ghi chú nguồn" value={vesselForm.source_note ?? ''} onChange={(value) => setVesselForm({ ...vesselForm, source_note: value || null })} /></div>
        <label><input type="checkbox" checked={vesselForm.active} onChange={(event) => setVesselForm({ ...vesselForm, active: event.target.checked })} /> Đang hoạt động</label><button className="btn-primary" style={{ alignSelf: 'flex-end' }} onClick={() => void saveVessel()} disabled={busy}><Save size={16} /> Lưu phương tiện</button>
      </div>

      {routeDraft && <div className="card" style={{ display: 'flex', flexDirection: 'column', gap: 16 }}><h3 className="card-title">Ngưỡng khai thác theo tuyến</h3><div className="form-group"><label className="form-label">Tuyến</label><select className="form-select" value={routeDraft.id} onChange={(event) => setRouteDraft(routes.find((route) => route.id === event.target.value) ?? null)}>{routes.map((route) => <option key={route.id} value={route.id}>{route.name}</option>)}</select></div><p style={{ fontSize: '.8rem', color: 'var(--text-secondary)' }}>Proxy phân vị 5% chỉ dùng sàng lọc nghiên cứu. Muốn đánh giá theo mớn nước + UKC, phải nhập cao độ đáy khảo sát cùng nguồn/hệ cao độ hoặc ngưỡng trong thông báo luồng còn hiệu lực.</p><div className="table-container"><table className="tech-table"><thead><tr><th>Waypoint</th><th>Khoảng cách</th><th>Cao độ đáy (m)</th><th>Mực nước tối thiểu (m)</th><th>Clearance (m)</th><th>Cơ sở</th><th>Nguồn và ghi chú</th></tr></thead><tbody>{routeDraft.waypoints.map((waypoint, index) => <tr key={waypoint.id}><td>{waypoint.name}</td><td>{waypoint.cumulative_distance_km} km</td><td><NullableNumber value={waypoint.bottom_elevation_m} onChange={(value) => setRouteDraft({ ...routeDraft, waypoints: routeDraft.waypoints.map((item, itemIndex) => itemIndex === index ? { ...item, bottom_elevation_m: value, constraint_basis: 'operator_input', constraint_source: null, constraint_note: 'Do người vận hành cập nhật.' } : item) })} /></td><td><NullableNumber value={waypoint.minimum_water_level_m} onChange={(value) => setRouteDraft({ ...routeDraft, waypoints: routeDraft.waypoints.map((item, itemIndex) => itemIndex === index ? { ...item, minimum_water_level_m: value, constraint_basis: 'operator_input', constraint_source: null, constraint_note: 'Do người vận hành cập nhật.' } : item) })} /></td><td><NullableNumber value={waypoint.minimum_clearance_m} onChange={(value) => setRouteDraft({ ...routeDraft, waypoints: routeDraft.waypoints.map((item, itemIndex) => itemIndex === index ? { ...item, minimum_clearance_m: value, constraint_basis: 'operator_input', constraint_source: null, constraint_note: 'Do người vận hành cập nhật.' } : item) })} /></td><td><select className="form-select" value={waypoint.constraint_basis} onChange={(event) => setRouteDraft({ ...routeDraft, waypoints: routeDraft.waypoints.map((item, itemIndex) => itemIndex === index ? { ...item, constraint_basis: event.target.value as Route['waypoints'][number]['constraint_basis'] } : item) })}><option value="unconfigured">Chưa cấu hình</option><option value="operator_input">Người vận hành nhập</option><option value="research_proxy">Proxy nghiên cứu</option><option value="official_operational_notice">Thông báo luồng</option><option value="surveyed_bathymetry">Khảo sát độ sâu</option></select></td><td><input className="form-input" style={{ minWidth: 260 }} value={waypoint.constraint_source ?? ''} placeholder="URL/số văn bản/hồ sơ" onChange={(event) => setRouteDraft({ ...routeDraft, waypoints: routeDraft.waypoints.map((item, itemIndex) => itemIndex === index ? { ...item, constraint_source: event.target.value || null } : item) })} /><small style={{ display: 'block', maxWidth: 300, marginTop: 4 }}>{waypoint.constraint_note}</small></td></tr>)}</tbody></table></div><button className="btn-primary" style={{ alignSelf: 'flex-end' }} onClick={() => void saveRoute()} disabled={busy}><Save size={16} /> Lưu ngưỡng tuyến</button></div>}
    </div>
  );
};

const TextField = ({ label, value, onChange }: { label: string; value: string; onChange: (value: string) => void }) => <div className="form-group"><label className="form-label">{label}</label><input className="form-input" value={value} onChange={(event) => onChange(event.target.value)} /></div>;
const NumberField = ({ label, value, step = 1, onChange }: { label: string; value: number; step?: number; onChange: (value: number) => void }) => <div className="form-group"><label className="form-label">{label}</label><input type="number" step={step} className="form-input" value={value} onChange={(event) => onChange(Number(event.target.value))} /></div>;
const SelectField = ({ label, value, options, onChange }: { label: string; value: string; options: string[]; onChange: (value: string) => void }) => <div className="form-group"><label className="form-label">{label}</label><select className="form-select" value={value} onChange={(event) => onChange(event.target.value)}>{options.map((option) => <option key={option} value={option}>{option}</option>)}</select></div>;
const JsonField = ({ label, value, onChange }: { label: string; value: string; onChange: (value: string) => void }) => <div className="form-group"><label className="form-label">{label}</label><textarea className="form-input" rows={5} style={{ fontFamily: 'var(--font-mono)' }} value={value} onChange={(event) => onChange(event.target.value)} /></div>;
const NullableNumber = ({ value, onChange }: { value: number | null; onChange: (value: number | null) => void }) => <input type="number" step="0.05" className="form-input" style={{ minWidth: 100 }} value={value ?? ''} placeholder="Chưa có" onChange={(event) => onChange(event.target.value === '' ? null : Number(event.target.value))} />;
