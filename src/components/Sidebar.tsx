import React from 'react';
import {
  LayoutDashboard,
  Waves,
  GitFork,
  TrendingUp,
  Navigation,
  Compass,
  Cpu,
  Orbit,
  Settings
} from 'lucide-react';

export type PageViewId =
  | 'dashboard'
  | 'waterlevel'
  | 'rivernetwork'
  | 'forecast'
  | 'journey'
  | 'recommendation'
  | 'aimodel'
  | 'simulation'
  | 'settings';

interface SidebarProps {
  activePage: PageViewId;
  onSelectPage: (pageId: PageViewId) => void;
}

export const Sidebar: React.FC<SidebarProps> = ({ activePage, onSelectPage }) => {
  const menuItems: { id: PageViewId; label: string; icon: React.ReactNode }[] = [
    { id: 'dashboard', label: 'Tổng quan', icon: <LayoutDashboard size={18} /> },
    { id: 'waterlevel', label: 'Mực nước', icon: <Waves size={18} /> },
    { id: 'rivernetwork', label: 'Mạng sông', icon: <GitFork size={18} /> },
    { id: 'simulation', label: 'Mô phỏng hành trình', icon: <Orbit size={18} /> },
    { id: 'forecast', label: 'Dự báo (LSTM & GNN)', icon: <TrendingUp size={18} /> },
    { id: 'journey', label: 'Phân tích hành trình', icon: <Navigation size={18} /> },
    { id: 'recommendation', label: 'Đề xuất khởi hành', icon: <Compass size={18} /> },
    { id: 'aimodel', label: 'Mô hình AI', icon: <Cpu size={18} /> },
    { id: 'settings', label: 'Cài đặt', icon: <Settings size={18} /> },
  ];

  return (
    <aside style={{
      width: '260px',
      backgroundColor: '#0F172A', // xanh navy đậm
      borderRight: '1px solid #1E293B',
      display: 'flex',
      flexDirection: 'column',
      height: '100%',
      zIndex: 20
    }}>
      {/* App Branding Header */}
      <div style={{
        padding: '20px',
        borderBottom: '1px solid #1E293B',
        display: 'flex',
        alignItems: 'center',
        gap: '12px'
      }}>
        <div style={{
          width: '36px',
          height: '36px',
          borderRadius: '8px',
          background: 'linear-gradient(135deg, #0284C7 0%, #0369A1 100%)',
          display: 'flex',
          alignItems: 'center',
          justifyContent: 'center',
          color: '#FFFFFF',
          fontWeight: 800,
          fontSize: '1rem',
          boxShadow: '0 2px 6px rgba(2, 132, 199, 0.4)'
        }}>
          MK
        </div>
        <div>
          <div style={{ fontWeight: 700, fontSize: '0.95rem', color: '#F8FAFC', letterSpacing: '0.02em' }}>
            MEKONG WATERWAY
          </div>
          <div style={{ fontSize: '0.7rem', color: '#94A3B8' }}>
            Decision Support System
          </div>
        </div>
      </div>

      {/* Navigation Links */}
      <nav style={{ flex: 1, padding: '16px 12px', display: 'flex', flexDirection: 'column', gap: '4px' }}>
        <div style={{
          fontSize: '0.7rem',
          fontWeight: 700,
          color: '#64748B',
          textTransform: 'uppercase',
          padding: '8px 12px',
          letterSpacing: '0.08em'
        }}>
          DANH MỤC CHỨC NĂNG
        </div>

        {menuItems.map((item) => {
          const isActive = activePage === item.id;
          return (
            <button
              key={item.id}
              onClick={() => onSelectPage(item.id)}
              style={{
                display: 'flex',
                alignItems: 'center',
                gap: '12px',
                padding: '11px 14px',
                borderRadius: '6px',
                border: 'none',
                backgroundColor: isActive ? 'rgba(2, 132, 199, 0.2)' : 'transparent',
                borderLeft: isActive ? '3.5px solid #38BDF8' : '3.5px solid transparent',
                color: isActive ? '#38BDF8' : '#94A3B8',
                fontWeight: isActive ? 600 : 500,
                fontSize: '0.875rem',
                cursor: 'pointer',
                textAlign: 'left',
                transition: 'all 0.15s ease',
                width: '100%'
              }}
              onMouseEnter={(e) => {
                if (!isActive) {
                  e.currentTarget.style.backgroundColor = '#1E293B';
                  e.currentTarget.style.color = '#F8FAFC';
                }
              }}
              onMouseLeave={(e) => {
                if (!isActive) {
                  e.currentTarget.style.backgroundColor = 'transparent';
                  e.currentTarget.style.color = '#94A3B8';
                }
              }}
            >
              <span style={{ color: isActive ? '#38BDF8' : '#64748B' }}>{item.icon}</span>
              <span>{item.label}</span>
            </button>
          );
        })}
      </nav>

      {/* Sidebar Footer Academic Tag */}
      <div style={{
        padding: '16px',
        borderTop: '1px solid #1E293B',
        fontSize: '0.725rem',
        color: '#64748B',
        display: 'flex',
        flexDirection: 'column',
        gap: '4px'
      }}>
        <div style={{ color: '#94A3B8', fontWeight: 600 }}>Hệ thống hỗ trợ xác định thời điểm khởi hành tàu thủy nội địa — ĐBSCL</div>
        <div>Hành lang Châu Đốc — Cần Thơ</div>
      </div>
    </aside>
  );
};
