import React from 'react';

export type StatusType = 'Normal' | 'Rising' | 'Falling' | 'Stable' | 'Warning' | 'HighRisk' | 'Demo' | 'Mock';

interface StatusBadgeProps {
  type: StatusType | string;
  label?: string;
}

export const StatusBadge: React.FC<StatusBadgeProps> = ({ type, label }) => {
  let badgeClass = 'badge-normal';
  let defaultText = label || type;

  switch (type) {
    case 'Normal':
    case 'normal':
    case 'completed':
    case 'feasible':
    case 'sufficient':
    case 'Bình thường':
    case 'Sẵn sàng':
    case 'Operational':
    case 'Đã tải':
      badgeClass = 'badge-normal';
      defaultText = label || 'Bình thường';
      break;
    case 'Rising':
    case 'rising':
    case 'Tăng':
      badgeClass = 'badge-rising';
      defaultText = label || 'Tăng';
      break;
    case 'Falling':
    case 'falling':
    case 'Giảm':
      badgeClass = 'badge-info';
      defaultText = label || 'Giảm';
      break;
    case 'Stable':
    case 'stable':
    case 'Ổn định':
      badgeClass = 'badge-normal';
      defaultText = label || 'Ổn định';
      break;
    case 'Warning':
    case 'caution':
    case 'warning':
    case 'unknown':
    case 'partial':
    case 'skipped':
    case 'insufficient_data':
    case 'pending':
    case 'Cảnh báo':
    case 'Hạn chế':
      badgeClass = 'badge-warning';
      defaultText = label || 'Cảnh báo';
      break;
    case 'HighRisk':
    case 'high_risk':
    case 'failed':
    case 'rejected':
    case 'no_feasible_option':
    case 'Rủi ro':
    case 'Nguy hiểm':
      badgeClass = 'badge-danger';
      defaultText = label || 'Rủi ro';
      break;
    case 'Demo':
    case 'Mock':
    case 'Mock Data':
      badgeClass = 'badge-mock';
      defaultText = label || 'Demo / Mock';
      break;
    default:
      badgeClass = 'badge-info';
      break;
  }

  return <span className={`badge ${badgeClass}`}>{defaultText}</span>;
};
