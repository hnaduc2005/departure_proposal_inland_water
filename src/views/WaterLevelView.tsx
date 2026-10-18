import React, { useCallback, useEffect, useMemo, useState } from 'react';
import { ResponsiveContainer, LineChart, Line, XAxis, YAxis, Tooltip, Legend, CartesianGrid } from 'recharts';
import { StatusBadge } from '../components/StatusBadge';
import { api, formatDateTime, formatTime, type Observation, type Station } from '../services/api';

const COLORS = ['#0284C7', '#0891B2', '#D97706', '#16A34A', '#7C3AED'];
const today = new Date().toISOString().slice(0, 10);

export const WaterLevelView: React.FC = () => {
  const [stations, setStations] = useState<Station[]>([]);
  const [observations, setObservations] = useState<Observation[]>([]);
  const [selectedStationId, setSelectedStationId] = useState('all');
  const [selectedDate, setSelectedDate] = useState(today);
  const [visible, setVisible] = useState<Record<string, boolean>>({});
  const [error, setError] = useState('');
  const [loading, setLoading] = useState(false);

  const load = useCallback(async () => {
    setLoading(true);
    try {
      const start = new Date(`${selectedDate}T00:00:00`).toISOString();
      const end = new Date(`${selectedDate}T23:59:59`).toISOString();
      const stationQuery = selectedStationId === 'all' ? '' : `&station_id=${encodeURIComponent(selectedStationId)}`;
      const [stationRows, observationRows] = await Promise.all([
        api.stations(),
        api.observations(`?start_at=${encodeURIComponent(start)}&end_at=${encodeURIComponent(end)}&limit=20000${stationQuery}`),
      ]);
      setStations(stationRows);
      setObservations(observationRows);
      setVisible((previous) => Object.fromEntries(stationRows.map((station) => [station.id, previous[station.id] ?? true])));
      setError('');
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : 'Không tải được dữ liệu mực nước');
    } finally {
      setLoading(false);
    }
  }, [selectedDate, selectedStationId]);

  useEffect(() => { void load(); }, [load]);

  const selectedStation = stations.find((station) => station.id === selectedStationId);
  const chartData = useMemo(() => {
    const grouped = new Map<string, Record<string, string | number>>();
    [...observations].reverse().forEach((item) => {
      const key = item.observed_at;
      const point = grouped.get(key) ?? { timestamp: key, time: formatTime(key) };
      point[item.station_id] = item.water_level_m;
      grouped.set(key, point);
    });
    return [...grouped.values()];
  }, [observations]);

  return (
    <div className="page-container">
      <div className="page-header"><div><h2 className="page-title">Theo dõi dữ liệu mực nước quan trắc</h2><p className="page-subtitle">Chuỗi thời gian thực lấy từ cơ sở dữ liệu backend, không sử dụng mock data</p></div><StatusBadge type={observations.length ? 'Normal' : 'Warning'} label={`${observations.length.toLocaleString('vi-VN')} bản ghi`} /></div>
      {error && <div className="card" style={{ color: '#B91C1C', borderColor: '#FCA5A5' }}>{error}</div>}

      <div className="card" style={{ display: 'flex', gap: 20, alignItems: 'end', flexWrap: 'wrap' }}>
        <div className="form-group" style={{ flex: 1, minWidth: 240 }}><label className="form-label">Trạm quan trắc</label><select className="form-select" value={selectedStationId} onChange={(event) => setSelectedStationId(event.target.value)}><option value="all">Tất cả trạm</option>{stations.map((station) => <option key={station.id} value={station.id}>{station.name} ({station.river})</option>)}</select></div>
        <div className="form-group"><label className="form-label">Ngày dữ liệu</label><input type="date" className="form-input" value={selectedDate} onChange={(event) => setSelectedDate(event.target.value)} /></div>
        <button className="btn-primary" onClick={() => void load()} disabled={loading}>{loading ? 'Đang tải…' : 'Làm mới'}</button>
      </div>

      <div className="grid-3" style={{ gridTemplateColumns: '2fr 1fr' }}>
        <div className="card">
          <div style={{ display: 'flex', justifyContent: 'space-between', flexWrap: 'wrap', gap: 12 }}><h3 className="card-title">Diễn biến mực nước thực đo (m)</h3><div style={{ display: 'flex', gap: 10, flexWrap: 'wrap' }}>{stations.map((station, index) => <label key={station.id} style={{ color: COLORS[index % COLORS.length], fontSize: '.75rem' }}><input type="checkbox" checked={visible[station.id] ?? true} onChange={() => setVisible((previous) => ({ ...previous, [station.id]: !previous[station.id] }))} /> {station.name}</label>)}</div></div>
          <div style={{ width: '100%', height: 350 }}>
            {chartData.length ? <ResponsiveContainer width="100%" height="100%"><LineChart data={chartData}><CartesianGrid strokeDasharray="3 3" stroke="#E2E8F0" /><XAxis dataKey="time" stroke="#475569" /><YAxis stroke="#475569" /><Tooltip /><Legend />{stations.map((station, index) => (visible[station.id] && (selectedStationId === 'all' || selectedStationId === station.id)) ? <Line key={station.id} type="monotone" dataKey={station.id} name={station.name} stroke={COLORS[index % COLORS.length]} strokeWidth={2.5} dot={false} connectNulls /> : null)}</LineChart></ResponsiveContainer> : <div className="empty-state">Không có dữ liệu trong ngày đã chọn.</div>}
          </div>
        </div>
        <div className="card"><h3 className="card-title">Thông tin trạm</h3>{selectedStation ? <div style={{ display: 'flex', flexDirection: 'column', gap: 12, fontSize: '.875rem' }}><div><small>TÊN TRẠM</small><div style={{ fontWeight: 700, color: '#0284C7' }}>{selectedStation.name}</div></div><div><small>MÃ TRẠM</small><div>{selectedStation.code}</div></div><div><small>HỆ THỐNG SÔNG</small><div>{selectedStation.river}</div></div><div><small>TỌA ĐỘ</small><div>{selectedStation.latitude}°N, {selectedStation.longitude}°E</div></div><div><small>BÁO ĐỘNG I / II / III</small><div>{selectedStation.warning_level_1_m ?? '—'} / {selectedStation.warning_level_2_m ?? '—'} / {selectedStation.warning_level_3_m ?? '—'} m</div></div></div> : <p style={{ color: 'var(--text-secondary)', fontSize: '.85rem' }}>Chọn một trạm để xem mã, tọa độ và ngưỡng báo động.</p>}</div>
      </div>

      <div className="card"><h3 className="card-title">Tổng hợp trạng thái hiện tại</h3><div className="table-container"><table className="tech-table"><thead><tr><th>Trạm</th><th>Mã</th><th>Mực nước</th><th>Xu hướng</th><th>Cập nhật</th><th>Trạng thái</th></tr></thead><tbody>{stations.map((station) => <tr key={station.id}><td style={{ fontWeight: 700 }}>{station.name}</td><td>{station.code}</td><td style={{ fontWeight: 700 }}>{station.current_level_m == null ? '—' : `${station.current_level_m.toFixed(2)} m`}</td><td><StatusBadge type={station.trend} /></td><td>{formatDateTime(station.observed_at)}</td><td><StatusBadge type={station.status} /></td></tr>)}</tbody></table></div></div>
    </div>
  );
};
