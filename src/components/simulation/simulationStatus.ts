import type { SimulationCondition } from '../../types/simulation';

export const CONDITION_META: Record<SimulationCondition, {
  label: string;
  color: string;
  className: string;
}> = {
  SAFE: { label: 'Phù hợp', color: '#22C55E', className: 'sim-condition-safe' },
  WARNING: { label: 'Cảnh báo', color: '#F59E0B', className: 'sim-condition-warning' },
  RESTRICTED: { label: 'Hạn chế', color: '#EF4444', className: 'sim-condition-restricted' },
  INSUFFICIENT_DATA: { label: 'Chưa đủ dữ liệu', color: '#94A3B8', className: 'sim-condition-unknown' },
};
