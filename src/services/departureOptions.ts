import type { DecisionOption } from './api';

export type DepartureSort = 'time' | 'recommendation';

export function orderDepartureOptions(options: readonly DecisionOption[], sort: DepartureSort): DecisionOption[] {
  return [...options].sort((a, b) => {
    if (sort === 'recommendation') {
      const rankA = a.feasible ? a.rank ?? Number.MAX_SAFE_INTEGER : Number.MAX_SAFE_INTEGER;
      const rankB = b.feasible ? b.rank ?? Number.MAX_SAFE_INTEGER : Number.MAX_SAFE_INTEGER;
      if (rankA !== rankB) return rankA - rankB;
    }
    return Date.parse(a.departure_at) - Date.parse(b.departure_at);
  });
}

export function departureOptionCounts(options: readonly DecisionOption[]) {
  return {
    total: options.length,
    recommended: options.filter(option => option.feasible).length,
    rejected: options.filter(option => !option.feasible && option.status !== 'insufficient_data').length,
    incomplete: options.filter(option => option.status === 'insufficient_data').length,
  };
}
