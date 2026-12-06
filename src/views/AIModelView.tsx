import React, { useCallback, useEffect, useState } from 'react';
import { CheckCircle2, Clock3, Cpu, Play, Upload } from 'lucide-react';
import { StatusBadge } from '../components/StatusBadge';
import { ModelImportModal } from '../components/ModelImportModal';
import { api, formatDateTime, type ModelImportKind, type ModelVersion } from '../services/api';

const SUPPORTED_ENGINES = ['builtin_seasonal_trend', 'builtin_idw', 'keras_lstm_numpy', 'torch_gnn_lstm_v1', 'route_gnn_v2', 'lstm2_tidal_route_v1'];

function modelKindLabel(model: ModelVersion): string {
  if (model.engine === 'lstm2_tidal_route_v1') return 'LSTM 2 trạm + nội suy triều · Châu Đốc → Cần Thơ';
  if (model.kind === 'SPATIOTEMPORAL') return 'GNN–LSTM · SPATIOTEMPORAL';
  if (model.kind === 'SPATIAL') return 'GNN · SPATIAL';
  return 'LSTM · TEMPORAL';
}

function isJointGnnLstm(model: ModelVersion): boolean {
  return model.engine === 'torch_gnn_lstm_v1';
}

export const AIModelView: React.FC = () => {
  const [models, setModels] = useState<ModelVersion[]>([]);
  const [modal, setModal] = useState<ModelImportKind | null>(null);
  const [activatingId, setActivatingId] = useState<string | null>(null);
  const [error, setError] = useState('');
  const [notice, setNotice] = useState('');

  const load = useCallback(async () => {
    try {
      setModels(await api.models());
      setError('');
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : 'Không tải được Model Registry');
    }
  }, []);

  useEffect(() => { void load(); }, [load]);

  const activate = async (model: ModelVersion) => {
    setActivatingId(model.id);
    setError('');
    try {
      await api.activateModel(model.id);
      window.dispatchEvent(new CustomEvent('forecast-model-changed', { detail: { scope: model.engine === 'lstm2_tidal_route_v1' ? 'simulation' : 'monitoring' } }));
      await load();
      setNotice(`Đã chọn ${model.name} cho ${model.engine === 'lstm2_tidal_route_v1' ? 'mô phỏng 2 trạm' : 'dự báo chung 5 trạm'}. Hãy chạy pipeline để cập nhật cả hai lượt dự báo.`);
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : 'Không kích hoạt được mô hình');
    } finally {
      setActivatingId(null);
    }
  };

  return (
    <div className="page-container">
      <div className="page-header">
        <div>
          <h2 className="page-title">Quản lý mô hình và đánh giá</h2>
          <p className="page-subtitle">Registry phiên bản, kiểm định artifact và chỉ số đánh giá từ dữ liệu thực</p>
        </div>
        <StatusBadge type="Normal" label={`${models.length} phiên bản đã đăng ký`} />
      </div>

      {error && <div className="card" style={{ color: '#B91C1C' }}>{error}</div>}
      <div className="card" style={{ fontSize: '.9rem' }}>
        <strong>Dự báo chung 5 trạm: {models.find(m => m.active && ['TEMPORAL', 'SPATIOTEMPORAL'].includes(m.kind) && m.engine !== 'lstm2_tidal_route_v1')?.name ?? 'Chưa chọn'}</strong>
        <p>Mô phỏng và đề xuất 2 trạm: <strong>{models.find(m => m.active && m.engine === 'lstm2_tidal_route_v1')?.name ?? 'Chưa chọn'}</strong></p>
        <p>Hai bộ chạy được chọn độc lập. Pipeline lấy quan trắc cả 5 trạm và tạo riêng dự báo chung, dự báo cho mô phỏng.</p>
        {notice && <p role="status">{notice}</p>}
        <button className="btn-secondary" disabled={activatingId !== null} onClick={async () => {
          setActivatingId('pipeline'); setError('');
          try { const result = await api.runPipeline(); setNotice(`Pipeline: ${result.status}${result.error_message ? ` — ${result.error_message}` : ''}`); }
          catch (reason) { setError(reason instanceof Error ? reason.message : 'Không chạy được pipeline'); }
          finally { setActivatingId(null); }
        }}>{activatingId === 'pipeline' ? 'Đang cập nhật dự báo…' : 'Cập nhật quan trắc 5 trạm và cả hai dự báo'}</button>
      </div>
      <div className="button-row">
        <button className="btn-secondary" onClick={() => setModal('LSTM')}><Upload size={16} /> Import LSTM</button>
        <button className="btn-secondary" onClick={() => setModal('GNN_LSTM')}><Upload size={16} /> Import GNN–LSTM</button>
        <button className="btn-secondary" onClick={() => setModal('HYBRID')}><Upload size={16} /> Import LSTM + nội suy</button>
      </div>

      <div className="grid-2">
        {models.map((model) => {
          const supported = SUPPORTED_ENGINES.includes(model.engine);
          const jointModel = isJointGnnLstm(model);
          const metric = model.latest_metric ?? model.benchmark_metric;
          const metricLabel = model.latest_metric
            ? 'Metrics 30 ngày từ đối soát thực tế'
            : 'Benchmark trên tập test của artifact';
          const sampleCount = model.latest_metric?.sample_count ?? model.benchmark_metric?.sample_values;
          return (
            <div key={model.id} className="card" style={{ display: 'flex', flexDirection: 'column', gap: 16 }}>
              <div className="section-heading model-card-heading">
                <div className="model-identity">
                  <Cpu size={24} color={model.kind === 'TEMPORAL' ? '#0284C7' : '#0891B2'} />
                  <div>
                    <h3 style={{ margin: 0, fontSize: '1.05rem' }}>{model.name}</h3>
                    <small>{modelKindLabel(model)} · {model.engine}</small>
                  </div>
                </div>
                <StatusBadge type={model.active && model.status === 'operational' ? 'Normal' : 'Warning'} label={model.active ? 'Đang kích hoạt' : 'Không kích hoạt · đã lưu'} />
              </div>

              <div className="grid-2" style={{ fontSize: '.85rem' }}>
                <div><small>VERSION</small><div style={{ fontWeight: 700 }}>{model.version}</div></div>
                <div><small>DATASET</small><div>{model.dataset_version ?? 'Chưa khai báo'}</div></div>
                <div><small>INPUT WINDOW</small><div>{model.input_window_steps ?? '—'} bước</div></div>
                <div><small>FORECAST HORIZON</small><div>{model.forecast_horizon_steps ?? '—'} bước</div></div>
                <div><small>TIME STEP</small><div>{model.time_step_minutes} phút</div></div>
                <div><small>REGISTERED</small><div>{formatDateTime(model.created_at)}</div></div>
              </div>

              {model.artifact_validated && (
                <div className="inline-notice" style={{ color: '#15803D', fontSize: '.82rem' }}>
                  <CheckCircle2 size={16} /> Gói mô hình và trọng số đã được backend kiểm định{jointModel && !model.simulation_compatible ? ' · Bản đối chiếu' : ''}
                </div>
              )}
              {model.engine === 'lstm2_tidal_route_v1' && <div style={{ fontSize: '.82rem', color: 'var(--text-secondary)' }}>
                Dùng 72 giờ tại Châu Đốc, Cần Thơ để dự báo 24 giờ. Nội suy biên độ/pha triều và phần dư theo lý trình.
                Chỉ số test bên dưới đo tại hai trạm; sai số giữa tuyến chưa được kiểm chứng.
              </div>}

              <div style={{ background: '#F8FAFC', border: '1px solid #E2E8F0', padding: 14 }}>
                <div style={{ fontSize: '.75rem', fontWeight: 700, marginBottom: 8 }}>{metricLabel.toUpperCase()}</div>
                {metric ? (
                  <div style={{ display: 'flex', justifyContent: 'space-between', fontFamily: 'var(--font-mono)', gap: 8, flexWrap: 'wrap' }}>
                    <span>RMSE: <strong>{metric.rmse_m?.toFixed(4) ?? '—'} m</strong></span>
                    <span>MAE: <strong>{metric.mae_m?.toFixed(4) ?? '—'} m</strong></span>
                    <span>R²: <strong>{metric.r2?.toFixed(4) ?? '—'}</strong></span>
                    <span>n={sampleCount}</span>
                  </div>
                ) : <div style={{ color: 'var(--text-muted)', fontSize: '.82rem' }}>Chưa có chỉ số đánh giá.</div>}
              </div>

              {!supported && (
                <div style={{ display: 'flex', alignItems: 'flex-start', gap: 8, fontSize: '.8rem', color: '#9A3412', background: '#FFF7ED', padding: 10 }}>
                  <Clock3 size={16} style={{ flex: '0 0 auto', marginTop: 1 }} />
                  <span>
                    {`Chưa có runtime adapter cho engine “${model.engine}”; mô hình chưa thể kích hoạt.`}
                  </span>
                </div>
              )}
              {model.activation_blocked_reason && <div style={{ fontSize: '.85rem', color: '#92400E' }}>{model.activation_blocked_reason}</div>}
              {!model.active && supported && model.activation_allowed && (
                <button className="btn-primary" disabled={activatingId !== null} onClick={() => void activate(model)}>
                  <Play size={16} /> {activatingId === model.id ? 'Đang kiểm định…' : model.engine === 'lstm2_tidal_route_v1' ? 'Dùng cho mô phỏng 2 trạm' : model.kind === 'SPATIAL' ? 'Dùng mô hình này' : 'Dùng cho dự báo chung 5 trạm'}
                </button>
              )}
            </div>
          );
        })}
      </div>

      {!models.length && !error && <div className="card empty-state">Chưa có mô hình nào trong registry.</div>}
      <ModelImportModal modelType={modal ?? 'LSTM'} isOpen={modal !== null} onClose={() => setModal(null)} onImported={() => void load()} />
    </div>
  );
};
