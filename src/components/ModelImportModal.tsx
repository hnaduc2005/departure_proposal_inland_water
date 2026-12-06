import React, { useEffect, useState } from 'react';
import { CheckCircle2, Upload, X } from 'lucide-react';
import { api, type ModelImportKind, type ModelVersion } from '../services/api';

interface ModelImportModalProps {
  modelType: ModelImportKind;
  isOpen: boolean;
  onClose: () => void;
  onImported?: () => void;
}

export const ModelImportModal: React.FC<ModelImportModalProps> = ({ modelType, isOpen, onClose, onImported }) => {
  const [selectedFile, setSelectedFile] = useState<File | null>(null);
  const [name, setName] = useState('');
  const [version, setVersion] = useState('1.0.0');
  const [imported, setImported] = useState<ModelVersion | null>(null);
  const [uploading, setUploading] = useState(false);
  const [error, setError] = useState('');
  const isJointModel = modelType === 'GNN_LSTM';
  const modelLabel = modelType === 'HYBRID' ? 'LSTM hai trạm + nội suy' : isJointModel ? 'GNN–LSTM' : 'LSTM';

  useEffect(() => {
    if (isOpen) {
      setName(modelType === 'HYBRID' ? 'LSTM hai trạm + nội suy triều' : isJointModel ? 'GNN–LSTM model' : 'LSTM model');
      setSelectedFile(null);
      setImported(null);
      setError('');
    }
  }, [isOpen, isJointModel, modelType]);

  if (!isOpen) return null;

  const handleUpload = async () => {
    if (!selectedFile) return;
    setUploading(true);
    setError('');
    try {
      const registeredModel = await api.importModel(selectedFile, name, modelType, version);
      setImported(registeredModel);
      onImported?.();
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : 'Không import được mô hình');
    } finally {
      setUploading(false);
    }
  };

  return (
    <div style={{ position: 'fixed', inset: 0, backgroundColor: 'rgba(15,23,42,.4)', backdropFilter: 'blur(4px)', zIndex: 2000, display: 'flex', alignItems: 'center', justifyContent: 'center', padding: 20 }}>
      <div className="model-import-dialog" role="dialog" aria-modal="true" aria-label={`Import mô hình ${modelLabel}`} style={{ backgroundColor: '#fff', border: '1px solid var(--border-glow)', borderRadius: 'var(--radius-md)', width: 500, maxWidth: '100%', padding: 24, display: 'flex', flexDirection: 'column', gap: 16 }}>
        <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
          <h3 style={{ margin: 0 }}>Import mô hình {modelLabel}</h3>
          <button className="icon-button" onClick={onClose} aria-label="Đóng"><X size={20} /></button>
        </div>

        <p style={{ margin: 0, fontSize: '.85rem', color: 'var(--text-secondary)' }}>
          {modelType === 'HYBRID'
            ? 'Tải gói LSTM hai trạm kết hợp nội suy đã đóng gói: trọng số, scaler, hệ số triều, hình học tuyến và bằng chứng mốc cao độ.'
            : isJointModel
            ? 'Tải lên một ZIP duy nhất do notebook huấn luyện GNN–LSTM xuất ra. Gói phải chứa trọng số LSTM temporal encoder, GNN, Forecast Head, graph, scaler và metadata tương ứng.'
            : 'Tải lên gói ZIP LSTM. Backend sẽ kiểm tra cấu trúc, tensor đầu vào/đầu ra và trọng số trước khi đăng ký.'}
        </p>

        {imported ? (
          <div style={{ display: 'flex', flexDirection: 'column', gap: 10 }}>
            <div style={{ padding: 20, backgroundColor: 'var(--status-normal-bg)', border: '1px solid var(--status-normal-border)', textAlign: 'center' }}>
              <CheckCircle2 size={36} color="#16A34A" />
              <div style={{ fontWeight: 700, color: '#16A34A' }}>
                {imported.artifact_validated
                  ? 'Đã kiểm định và đăng ký mô hình thành công'
                  : 'Đã đăng ký artifact; chưa có bộ kiểm định chuyên dụng'}
              </div>
            </div>
            {(isJointModel || modelType === 'HYBRID') && (
              <div style={{ display: 'flex', alignItems: 'flex-start', gap: 8, padding: 12, color: '#15803D', background: '#F0FDF4', fontSize: '.82rem' }}>
                <CheckCircle2 size={17} style={{ flex: '0 0 auto', marginTop: 1 }} />
                <span>Bộ chạy đã sẵn sàng. Đóng hộp thoại và chọn “Dùng mô hình này” trong Quản lý mô hình.</span>
              </div>
            )}
          </div>
        ) : (
          <>
            <div className="grid-2">
              <div className="form-group">
                <label className="form-label">Tên mô hình</label>
                <input className="form-input" value={name} onChange={(event) => setName(event.target.value)} />
              </div>
              <div className="form-group">
                <label className="form-label">Phiên bản</label>
                <input className="form-input" value={version} onChange={(event) => setVersion(event.target.value)} />
              </div>
            </div>
            <div style={{ border: '2px dashed var(--border-color)', borderRadius: 'var(--radius-md)', padding: 28, textAlign: 'center', backgroundColor: '#F8FAFC' }}>
              <Upload size={32} color="#0284C7" />
              <div style={{ margin: 8, fontWeight: 600 }}>{selectedFile?.name ?? `Chọn gói ZIP ${modelLabel}`}</div>
              <input type="file" accept=".zip,application/zip" onChange={(event) => setSelectedFile(event.target.files?.[0] ?? null)} />
            </div>
          </>
        )}

        {error && <div style={{ color: '#B91C1C', fontSize: '.85rem' }}>{error}</div>}
        <div className="button-row">
          <button onClick={onClose} className="btn-secondary">{imported ? 'Đóng' : 'Hủy'}</button>
          {!imported && (
            <button onClick={() => void handleUpload()} className="btn-primary" disabled={!selectedFile || !name || !version || uploading}>
              {uploading ? 'Đang tải…' : `Import ${modelLabel}`}
            </button>
          )}
        </div>
      </div>
    </div>
  );
};
