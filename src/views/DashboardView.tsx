import React, { useCallback, useEffect, useMemo, useState } from 'react';
import { ResponsiveContainer, LineChart, Line, XAxis, YAxis, Tooltip, Legend, CartesianGrid } from 'recharts';
import { RefreshCw } from 'lucide-react';
import { StatusBadge } from '../components/StatusBadge';
import { MapView } from '../components/MapView';
import { api, decisionStatusLabel, formatDateTime, formatTime, type Dashboard, type DecisionRun, type Readiness } from '../services/api';
import { departureWindow, displayedOption, useSimulatedDepartures, type DepartureScenario } from '../hooks/useSimulatedDepartures';
import { simulationApi } from '../services/simulationApi';

const COLORS = ['#0284C7', '#0891B2', '#D97706', '#16A34A', '#7C3AED'];

export const DashboardView: React.FC<{ lastComparison: DecisionRun | null; onCompare: () => void }> = ({ lastComparison, onCompare }) => {
  const [data, setData] = useState<Dashboard | null>(null);
  const [readiness, setReadiness] = useState<Readiness | null>(null);
  const [error, setError] = useState('');
  const [running, setRunning] = useState(false);

  const load = useCallback(async () => {
    try {
      const [dashboard, systemReadiness] = await Promise.all([api.dashboard(), api.readiness()]);
      setData(dashboard);
      setReadiness(systemReadiness);
      setError('');
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : 'Không thể kết nối backend');
    }
  }, []);

  useEffect(() => {
    void load();
    const timer = window.setInterval(() => void load(), 60_000);
    return () => window.clearInterval(timer);
  }, [load]);

  const chartData = useMemo(
    () => (data?.observation_series ?? []).map((point) => ({ ...point, time: formatTime(String(point.timestamp)) })),
    [data],
  );
  const [defaults, setDefaults] = useState<DepartureScenario | null>(null);
  const [configIssue, setConfigIssue] = useState('');
  const forecastId = data?.simulation_forecast_run?.id;
  const previous = lastComparison?.forecast?.mode === 'HISTORICAL' || (forecastId && lastComparison?.forecast_run_id === forecastId) ? lastComparison : null;
  useEffect(() => {
    let active = true;
    if (previous || !data) return;
    setDefaults(null); setConfigIssue('');
    simulationApi.getConfig().then(next => { if (active) setDefaults(next.defaults); },
      reason => { if (active) setConfigIssue(reason instanceof Error ? reason.message : 'Không tải được kịch bản.'); });
    return () => { active = false; };
  }, [previous, forecastId, !!data]);
  const comparison = useSimulatedDepartures(!previous && defaults?.vesselId ? departureWindow(defaults) : null);
  const decision = previous ?? comparison.result;
  const selected = displayedOption(decision);

  const runPipeline = async () => {
    setRunning(true);
    try {
      await api.runPipeline();
      await load();
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : 'Pipeline không chạy được');
    } finally {
      setRunning(false);
    }
  };

  return (
    <div className="page-container">
      <div className="page-header">
        <div>
          <h2 className="page-title">Tổng quan</h2>
          <p className="page-subtitle">Dữ liệu quan trắc, dự báo và đánh giá hành trình trên mạng đường thủy Đồng bằng sông Cửu Long</p>
        </div>
        <div className="button-row">
          <StatusBadge type={readiness?.status === 'ready' ? 'Normal' : 'Warning'} label={readiness?.status === 'ready' ? 'Hệ thống end-to-end sẵn sàng' : 'Hệ thống đang suy giảm'} />
          <button className="btn-primary" onClick={runPipeline} disabled={running}>
            <RefreshCw size={16} /> {running ? 'Đang chạy…' : 'Chạy pipeline'}
          </button>
        </div>
      </div>

      {error && <div className="card" style={{ borderColor: '#FCA5A5', color: '#B91C1C' }}>Không tải được dữ liệu từ máy chủ: {error}.</div>}
      {readiness?.status === 'degraded' && <div className="card" style={{ borderColor: '#FCD34D', color: '#92400E' }}>Đã kết nối backend; một số thành phần vận hành chưa sẵn sàng: {readiness.reasons.join('; ') || 'Đang kiểm tra dữ liệu và mô hình'}.</div>}
      {readiness?.input_configuration.advisory_only && <div className="card" style={{ borderColor: '#7DD3FC', color: '#075985' }}>Hành trình dùng đáy luồng, hình học và giới hạn tốc độ giả định nghiên cứu. Kết quả không thay thế thông báo luồng, khảo sát độ sâu hoặc quyết định của người điều khiển phương tiện.</div>}

      <div className="grid-5">
        <div className="kpi-card"><span className="kpi-label">Trạm quan trắc</span><span className="kpi-value" style={{ color: '#0284C7' }}>{data?.stations.length ?? 0} trạm</span><span className="kpi-subtext">{data?.stations.map((item) => item.name).join(', ') || 'Đang tải…'}</span></div>
        <div className="kpi-card"><span className="kpi-label">Chu kỳ pipeline</span><span className="kpi-value" style={{ color: '#16A34A' }}>{data?.pipeline_status.interval_minutes ?? 15} phút</span><span className="kpi-subtext">Lần kế: {formatDateTime(data?.pipeline_status.next_run_at)}</span></div>
        <div className="kpi-card"><span className="kpi-label">Mạng sông</span><span className="kpi-value" style={{ color: '#16A34A' }}>{(data?.network.nodes ?? 0).toLocaleString('vi-VN')} nút</span><span className="kpi-subtext">{(data?.network.edges ?? 0).toLocaleString('vi-VN')} cạnh đã nạp vào CSDL</span></div>
        <div className="kpi-card"><span className="kpi-label">Dự báo gần nhất</span><span className="kpi-value" style={{ color: '#0891B2' }}>{data?.latest_forecast_run?.status ?? 'Chưa có'}</span><span className="kpi-subtext">{formatDateTime(data?.latest_forecast_run?.generated_at)}</span></div>
        <div className="kpi-card"><span className="kpi-label">Pipeline gần nhất</span><span className="kpi-value" style={{ color: data?.pipeline_status.last_run?.status === 'completed' ? '#16A34A' : '#D97706' }}>{data?.pipeline_status.last_run?.status ?? 'Chưa chạy'}</span><span className="kpi-subtext">Nhận {data?.pipeline_status.last_run?.observations_received ?? 0}, ghi {data?.pipeline_status.last_run?.observations_inserted ?? 0} bản ghi</span></div>
      </div>

      <div className="grid-3 grid-main">
        <div className="card" style={{ display: 'flex', flexDirection: 'column' }}>
          <div style={{ display: 'flex', justifyContent: 'space-between', marginBottom: 16 }}><h3 className="card-title" style={{ margin: 0 }}>Mực nước quan trắc 24 giờ gần nhất</h3><span style={{ fontSize: '.75rem', color: 'var(--text-muted)' }}>Đơn vị: mét</span></div>
          <div style={{ width: '100%', height: 320 }}>
            {chartData.length ? <ResponsiveContainer width="100%" height="100%">
              <LineChart data={chartData} margin={{ top: 10, right: 20, left: -10 }}>
                <CartesianGrid strokeDasharray="3 3" stroke="#E2E8F0" /><XAxis dataKey="time" stroke="#475569" fontSize={12} /><YAxis stroke="#475569" fontSize={12} /><Tooltip /><Legend wrapperStyle={{ fontSize: 12 }} />
                {data?.stations.map((station, index) => <Line key={station.id} type="monotone" dataKey={station.id} name={station.name} stroke={COLORS[index % COLORS.length]} strokeWidth={2.5} dot={false} connectNulls />)}
              </LineChart>
            </ResponsiveContainer> : <div className="empty-state">Chưa có dữ liệu quan trắc. Hãy cấu hình API hoặc nhập dữ liệu thủ công.</div>}
          </div>
        </div>

        <div style={{ display: 'flex', flexDirection: 'column', gap: 20 }}>
          <div className="card" style={{ border: '1px solid #BAE6FD', backgroundColor: '#F0F9FF' }}>
            <div className="section-heading"><span className="kpi-label">Khởi hành theo mô phỏng</span>
              {selected && <StatusBadge type={selected.status} label={decisionStatusLabel(selected.status)} />}</div>
            <h3>{selected?.feasible ? formatDateTime(selected.departure_at) : selected ? 'Hoãn khởi hành'
              : decision || configIssue || comparison.error ? 'Chưa đủ dữ liệu để chọn giờ' : 'Đang tính đề xuất…'}</h3>
            <p>{selected ? `${selected.feasible ? 'ETA ' + formatDateTime(selected.eta_at) : 'Giờ mô phỏng gần ngưỡng nhất ' + formatDateTime(selected.departure_at)} · dự trữ nhỏ nhất ${selected.minimum_safety_margin_m?.toFixed(2)} m tại ${selected.bottleneck_name}.`
              : configIssue || comparison.error || decision?.explanations.at(-1)}</p>
            {decision?.forecast?.mode === 'HISTORICAL' && <p>Kịch bản tái dựng lịch sử.</p>}
            <button className="btn-secondary" onClick={onCompare}>So sánh giờ khởi hành</button>
          </div>
          <div className="card"><h3 className="card-title">Trạng thái hệ thống</h3><div style={{ display: 'flex', flexDirection: 'column', gap: 10, fontSize: '.85rem' }}>
            <div style={{ display: 'flex', justifyContent: 'space-between' }}><span>Bộ lập lịch</span><StatusBadge type={data?.pipeline_status.scheduler_running ? 'Normal' : 'Warning'} label={data?.pipeline_status.scheduler_running ? 'Đang chạy' : 'Đang tắt'} /></div>
            <div style={{ display: 'flex', justifyContent: 'space-between' }}><span>Dữ liệu quan trắc</span><StatusBadge type={chartData.length ? 'Normal' : 'Warning'} label={chartData.length ? 'Có dữ liệu' : 'Chưa có'} /></div>
            <div style={{ display: 'flex', justifyContent: 'space-between' }}><span>Mạng sông</span><StatusBadge type={(data?.network.nodes ?? 0) > 0 ? 'Normal' : 'Warning'} label={(data?.network.nodes ?? 0) > 0 ? 'Sẵn sàng' : 'Chưa nạp'} /></div>
            <div style={{ display: 'flex', justifyContent: 'space-between' }}><span>Runtime dự báo</span><StatusBadge type={readiness?.model.ready ? 'Normal' : 'Warning'} label={readiness?.model.engine ?? 'Chưa sẵn sàng'} /></div>
            <div style={{ display: 'flex', justifyContent: 'space-between' }}><span>Cấu hình đầu vào</span><StatusBadge type={readiness?.input_configuration.ready ? 'Normal' : 'Warning'} label={readiness?.input_configuration.advisory_only ? 'Đủ cho nghiên cứu' : readiness?.input_configuration.ready ? 'Đầy đủ' : 'Còn thiếu'} /></div>
            <div style={{ display: 'flex', justifyContent: 'space-between' }}><span>Dữ liệu mưa/triều</span><StatusBadge type={readiness?.supplemental.status === 'success' ? 'Normal' : 'Warning'} label={readiness?.supplemental.status ?? 'Chưa kiểm tra'} /></div>
          </div></div>
        </div>
      </div>

      <div className="grid-2">
        <div className="card"><h3 className="card-title">Mạng sông và trạm quan trắc</h3><MapView height="260px" miniMap /></div>
        <div className="card"><h3 className="card-title">Tổng quan trạm quan trắc</h3><div className="table-container"><table className="tech-table"><thead><tr><th>Trạm</th><th>Sông</th><th>Mực nước</th><th>Xu hướng</th><th>Trạng thái</th></tr></thead><tbody>
          {(data?.stations ?? []).map((station) => <tr key={station.id}><td style={{ fontWeight: 600 }}>{station.name}</td><td>{station.river}</td><td style={{ fontFamily: 'var(--font-mono)', fontWeight: 700 }}>{station.current_level_m == null ? '—' : `${station.current_level_m.toFixed(2)} m`}</td><td><StatusBadge type={station.trend} /></td><td><StatusBadge type={station.status} /></td></tr>)}
        </tbody></table></div></div>
      </div>
    </div>
  );
};
