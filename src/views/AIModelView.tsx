import React, { useCallback, useEffect, useState } from 'react';
import { CheckCircle2, Clock3, Cpu, Play, Upload } from 'lucide-react';
import { StatusBadge } from '../components/StatusBadge';
import { ModelImportModal } from '../components/ModelImportModal';
import { api, formatDateTime, type ModelImportKind, type ModelVersion } from '../services/api';

const SUPPORTED_ENGINES = ['builtin_seasonal_trend', 'builtin_idw', 'keras_lstm_numpy', 'torch_gnn_lstm_v1'];

function modelKindLabel(model: ModelVersion): string {
  if (model.kind === 'SPATIOTEMPORAL') return 'GNN–LSTM · SPATIOTEMPORAL';
  if (model.kind === 'SPATIAL') return 'GNN · SPATIAL';
  return 'LSTM · TEMPORAL';
}

function isJointGnnLstm(model: ModelVersion): boolean {
  return model.kind === 'SPATIOTEMPORAL' || model.engine === 'torch_gnn_lstm_v1';
}

export const AIModelView: React.FC = () => {
  const [models, setModels] = useState<ModelVersion[]>([]);
  const [modal, setModal] = useState<ModelImportKind | null>(null);
  const [activatingId, setActivatingId] = useState<string | null>(null);
  const [error, setError] = useState('');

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
      await load();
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
      <div style={{ display: 'flex', gap: 10, justifyContent: 'flex-end' }}>
        <button className="btn-secondary" onClick={() => setModal('LSTM')}><Upload size={16} /> Import LSTM</button>
        <button className="btn-secondary" onClick={() => setModal('GNN_LSTM')}><Upload size={16} /> Import GNN–LSTM</button>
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
              <div style={{ display: 'flex', justifyContent: 'space-between', gap: 12 }}>
                <div style={{ display: 'flex', gap: 10 }}>
                  <Cpu size={24} color={model.kind === 'TEMPORAL' ? '#0284C7' : '#0891B2'} />
                  <div>
                    <h3 style={{ margin: 0, fontSize: '1.05rem' }}>{model.name}</h3>
                    <small>{modelKindLabel(model)} · {model.engine}</small>
                  </div>
                </div>
                <StatusBadge type={model.active && model.status === 'operational' ? 'Normal' : 'Warning'} label={model.active ? `${model.status} · active` : model.status} />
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
                <div style={{ display: 'flex', alignItems: 'center', gap: 8, color: '#15803D', fontSize: '.82rem' }}>
                  <CheckCircle2 size={16} /> Artifact, graph và trọng số đã được backend kiểm định{jointModel && !model.simulation_compatible ? ' · Bản đối chiếu' : ''}
                </div>
              )}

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
                  <Play size={16} /> {activatingId === model.id ? 'Đang kiểm định…' : 'Kích hoạt mô hình'}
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
