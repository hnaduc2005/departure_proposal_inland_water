import React from 'react';
import { LayoutDashboard, Waves, GitFork, TrendingUp, Navigation, Compass, Cpu, Orbit, Settings, X } from 'lucide-react';

export type PageViewId = 'dashboard' | 'waterlevel' | 'rivernetwork' | 'forecast' | 'journey' | 'recommendation' | 'aimodel' | 'simulation' | 'settings';

interface SidebarProps {
  activePage: PageViewId;
  onSelectPage: (pageId: PageViewId) => void;
  open: boolean;
  onClose: () => void;
}

export const Sidebar: React.FC<SidebarProps> = ({ activePage, onSelectPage, open, onClose }) => {
  const menuItems = [
    { id: 'dashboard', label: 'Tổng quan', icon: LayoutDashboard },
    { id: 'waterlevel', label: 'Mực nước', icon: Waves },
    { id: 'rivernetwork', label: 'Mạng sông', icon: GitFork },
    { id: 'simulation', label: 'Mô phỏng hành trình', icon: Orbit },
    { id: 'forecast', label: 'Dự báo (LSTM & GNN)', icon: TrendingUp },
    { id: 'journey', label: 'Phân tích hành trình', icon: Navigation },
    { id: 'recommendation', label: 'Đề xuất khởi hành', icon: Compass },
    { id: 'aimodel', label: 'Mô hình AI', icon: Cpu },
    { id: 'settings', label: 'Cài đặt', icon: Settings },
  ] as const;

  return (
    <>
      {open && <button className="navigation-backdrop" onClick={onClose} tabIndex={-1} aria-label="Đóng danh mục chức năng" />}
      <aside id="app-sidebar" className={`app-sidebar${open ? ' is-open' : ''}`} aria-label="Danh mục chức năng">
        <div className="sidebar-brand">
          <div className="brand-mark" aria-hidden="true">MK</div>
          <div className="brand-copy"><strong>MEKONG WATERWAY</strong><span>Decision Support System</span></div>
          <button className="sidebar-close icon-button" onClick={onClose} aria-label="Đóng menu"><X size={20} /></button>
        </div>
        <nav className="sidebar-navigation" aria-label="Điều hướng chính">
          <div className="sidebar-section-label">DANH MỤC CHỨC NĂNG</div>
          {menuItems.map(({ id, label, icon: Icon }) => (
            <button key={id} className={`nav-item${activePage === id ? ' is-active' : ''}`} onClick={() => onSelectPage(id)} aria-current={activePage === id ? 'page' : undefined} aria-label={label} title={label}>
              <span className="nav-icon" aria-hidden="true"><Icon size={19} /></span><span className="nav-label">{label}</span>
            </button>
          ))}
        </nav>
        <div className="sidebar-footer"><strong>Hệ thống hỗ trợ xác định thời điểm khởi hành tàu thủy nội địa — ĐBSCL</strong><span>Hành lang Châu Đốc — Cần Thơ</span></div>
      </aside>
    </>
  );
};
