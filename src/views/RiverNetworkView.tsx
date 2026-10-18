import React, { useState } from 'react';
import { MapView } from '../components/MapView';
import { NodeDetailDrawer } from '../components/NodeDetailDrawer';
import type { MapPointNode } from '../services/csvLoader';
import { StatusBadge } from '../components/StatusBadge';

export const RiverNetworkView: React.FC = () => {
  const [selectedNode, setSelectedNode] = useState<MapPointNode | null>(null);

  return (
    <div className="page-container" style={{ position: 'relative' }}>
      <div className="page-header">
        <div>
          <h2 className="page-title">Bản đồ đồ thị mạng sông (River Network Graph)</h2>
          <p className="page-subtitle">
            Trực quan hóa cấu trúc đồ thị mạng giao thông thủy ĐBSCL được trích xuất từ 33.395 tọa độ file CSV
          </p>
        </div>
        <div style={{ display: 'flex', gap: '10px' }}>
          <StatusBadge type="Normal" label="Network CSV: 2.519 polylines" />
          <StatusBadge type="Normal" label="Dữ liệu mạng sông CSV" />
        </div>
      </div>

      {/* Main Map Canvas Card */}
      <div className="card" style={{ padding: '12px', position: 'relative' }}>
        <MapView
          height="620px"
          miniMap={false}
          onNodeClick={(node) => setSelectedNode(node)}
          selectedNodeId={selectedNode?.id}
        />

        {/* Side Panel Drawer when node clicked */}
        <NodeDetailDrawer node={selectedNode} onClose={() => setSelectedNode(null)} />
      </div>

      {/* Technical Graph Summary Info */}
      <div className="grid-4">
        <div className="card">
          <div className="kpi-label">Hệ Thống Sông Tiền</div>
          <div style={{ fontWeight: 700, fontSize: '1rem', color: '#0284C7', marginTop: '4px' }}>
            River_Mekong
          </div>
          <div style={{ fontSize: '0.75rem', color: 'var(--text-muted)' }}>7.809 điểm tọa độ CSV</div>
        </div>

        <div className="card">
          <div className="kpi-label">Hệ Thống Sông Hậu</div>
          <div style={{ fontWeight: 700, fontSize: '1rem', color: '#06B6D4', marginTop: '4px' }}>
            River_maintributary
          </div>
          <div style={{ fontSize: '0.75rem', color: 'var(--text-muted)' }}>25.586 điểm tọa độ CSV</div>
        </div>

        <div className="card">
          <div className="kpi-label">Luồng Kết Nối Vàm Nao</div>
          <div style={{ fontWeight: 700, fontSize: '1rem', color: '#F59E0B', marginTop: '4px' }}>
            Sông Vàm Nao
          </div>
          <div style={{ fontSize: '0.75rem', color: 'var(--text-muted)' }}>Nối 2 nhánh sông chính</div>
        </div>

        <div className="card">
          <div className="kpi-label">Cảng Thủy Nội Địa</div>
          <div style={{ fontWeight: 700, fontSize: '1rem', color: '#10B981', marginTop: '4px' }}>
            4 Cảng Chính
          </div>
          <div style={{ fontSize: '0.75rem', color: 'var(--text-muted)' }}>Đồng Tháp, Long Xuyên, Vĩnh Long, Cần Thơ</div>
        </div>
      </div>
    </div>
  );
};
