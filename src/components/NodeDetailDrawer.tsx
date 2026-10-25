import React from 'react';
import type { MapPointNode } from '../services/csvLoader';
import { StatusBadge } from './StatusBadge';
import { X } from 'lucide-react';

interface NodeDetailDrawerProps {
  node: MapPointNode | null;
  onClose: () => void;
}

export const NodeDetailDrawer: React.FC<NodeDetailDrawerProps> = ({ node, onClose }) => {
  if (!node) return null;

  return (
    <div className="node-detail-drawer" style={{
      position: 'absolute',
      top: '16px',
      right: '16px',
      width: '320px',
      backgroundColor: 'rgba(255, 255, 255, 0.98)',
      backdropFilter: 'blur(12px)',
      border: '1px solid var(--border-glow)',
      borderRadius: 'var(--radius-md)',
      padding: '20px',
      zIndex: 1000,
      boxShadow: '0 10px 25px rgba(0, 0, 0, 0.12)',
      color: 'var(--text-primary)',
      display: 'flex',
      flexDirection: 'column',
      gap: '14px'
    }}>
      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
        <h3 style={{ fontSize: '1.05rem', fontWeight: 700, margin: 0, color: 'var(--text-primary)' }}>
          Chi tiết đối tượng
        </h3>
        <button
          onClick={onClose}
          style={{
            background: 'none',
            border: 'none',
            color: 'var(--text-muted)',
            cursor: 'pointer',
            padding: '4px'
          }}
        >
          <X size={18} />
        </button>
      </div>

      <div style={{ display: 'flex', flexDirection: 'column', gap: '10px', fontSize: '0.85rem' }}>
        <div>
          <div style={{ color: 'var(--text-muted)', fontSize: '0.75rem' }}>TÊN NODE / TRẠM</div>
          <div style={{ fontWeight: 700, fontSize: '1rem', color: '#0284C7' }}>{node.name}</div>
        </div>

        <div>
          <div style={{ color: 'var(--text-muted)', fontSize: '0.75rem' }}>LOẠI NODE</div>
          <div style={{ fontWeight: 600 }}>
            {node.type === 'tram_nghien_cuu' ? 'Trạm quan trắc thủy văn' : node.type === 'cang' ? 'Cảng đường thủy nội địa' : 'Nút mạng sông'}
          </div>
        </div>

        {node.stationCode && (
          <div>
            <div style={{ color: 'var(--text-muted)', fontSize: '0.75rem' }}>MÃ TRẠM</div>
            <div style={{ fontFamily: 'var(--font-mono)' }}>{node.stationCode}</div>
          </div>
        )}

        <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: '8px' }}>
          <div>
            <div style={{ color: 'var(--text-muted)', fontSize: '0.75rem' }}>VĨ ĐỘ (°N)</div>
            <div style={{ fontFamily: 'var(--font-mono)' }}>{node.lat.toFixed(6)}</div>
          </div>
          <div>
            <div style={{ color: 'var(--text-muted)', fontSize: '0.75rem' }}>KINH ĐỘ (°E)</div>
            <div style={{ fontFamily: 'var(--font-mono)' }}>{node.lng.toFixed(6)}</div>
          </div>
        </div>

        <div>
          <div style={{ color: 'var(--text-muted)', fontSize: '0.75rem' }}>HỆ THỐNG SÔNG</div>
          <div>{node.riverName || 'Lưu vực Sông Tiền - Sông Hậu'}</div>
        </div>

        <div>
          <div style={{ color: 'var(--text-muted)', fontSize: '0.75rem' }}>DỮ LIỆU THỦY VĂN</div>
          <div style={{ fontSize: '0.82rem', color: 'var(--text-secondary)' }}>
            {node.type === 'tram_nghien_cuu'
              ? 'Mực nước thực đo được hiển thị tại trang Quan trắc.'
              : 'Chỉ có giá trị sau khi pipeline tạo dự báo không gian.'}
          </div>
        </div>

        <div>
          <div style={{ color: 'var(--text-muted)', fontSize: '0.75rem', marginBottom: '4px' }}>TRẠNG THÁI ĐÁNH GIÁ</div>
          <StatusBadge type="Warning" label="Chưa đánh giá tại node này" />
        </div>
      </div>
    </div>
  );
};
