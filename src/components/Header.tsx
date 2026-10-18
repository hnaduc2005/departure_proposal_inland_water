import React from 'react';
import { StatusBadge } from './StatusBadge';
import { Clock, Layers } from 'lucide-react';

export const Header: React.FC = () => {
  return (
    <header style={{
      height: '64px',
      backgroundColor: '#FFFFFF',
      borderBottom: '1px solid var(--border-color)',
      display: 'flex',
      alignItems: 'center',
      justifyContent: 'space-between',
      padding: '0 24px',
      zIndex: 10
    }}>
      {/* Left system title info */}
      <div style={{ display: 'flex', alignItems: 'center', gap: '16px' }}>
        <div style={{ display: 'flex', alignItems: 'center', gap: '8px' }}>
          <Layers size={22} color="#0284C7" />
          <h1 style={{ fontSize: '1.05rem', fontWeight: 700, color: 'var(--text-primary)', letterSpacing: '-0.01em' }}>
            HỆ THỐNG HỖ TRỢ XÁC ĐỊNH THỜI ĐIỂM KHỜI HÀNH TÀU THỦY NỘI ĐỊA — ĐBSCL
          </h1>
        </div>
        <StatusBadge type="Demo" label="" />
      </div>

      {/* Right side operational status */}
      <div style={{ display: 'flex', alignItems: 'center', gap: '20px', fontSize: '0.8rem' }}>
        <div style={{ display: 'flex', alignItems: 'center', gap: '6px', color: 'var(--text-secondary)' }}>
          <Clock size={16} color="#0284C7" />
          <span>Thời gian hệ thống: <strong style={{ fontFamily: 'var(--font-mono)', color: 'var(--text-primary)' }}>12:06 24/08/2026</strong></span>
        </div>
      </div>
    </header>
  );
};
