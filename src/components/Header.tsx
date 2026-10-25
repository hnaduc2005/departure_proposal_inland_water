import React, { useEffect, useState } from 'react';
import { StatusBadge } from './StatusBadge';
import { Clock, Layers, Menu } from 'lucide-react';

interface HeaderProps {
  navigationOpen: boolean;
  onToggleNavigation: () => void;
}

export const Header: React.FC<HeaderProps> = ({ navigationOpen, onToggleNavigation }) => {
  const [now, setNow] = useState(() => new Date());
  useEffect(() => {
    const timer = window.setInterval(() => setNow(new Date()), 30_000);
    return () => window.clearInterval(timer);
  }, []);
  return (
    <header className="app-header">
      <button className="navigation-toggle icon-button" onClick={onToggleNavigation} aria-label="Mở danh mục chức năng" aria-expanded={navigationOpen} aria-controls="app-sidebar"><Menu size={22} /></button>
      <div className="header-primary">
        <div className="header-title"><Layers size={22} aria-hidden="true" /><h1><span className="header-title-full">Hệ thống hỗ trợ xác định thời điểm khởi hành tàu thủy nội địa — ĐBSCL</span><span className="header-title-short">Hỗ trợ khởi hành tàu thủy</span></h1></div>
        <StatusBadge type="Demo" label="Luồng tuyến giả định" />
      </div>
      <div className="header-clock"><Clock size={16} aria-hidden="true" /><div><span>Giờ Việt Nam</span><time dateTime={now.toISOString()}>{now.toLocaleString('vi-VN', { timeZone: 'Asia/Ho_Chi_Minh', hour: '2-digit', minute: '2-digit', day: '2-digit', month: '2-digit', year: 'numeric' })}</time></div></div>
    </header>
  );
};
