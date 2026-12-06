import { useState } from 'react';
import { displayedOption } from '../hooks/useSimulatedDepartures';
import { decisionStatusLabel, formatDateTime, type DecisionOption, type DecisionRun } from '../services/api';
import { departureOptionCounts, orderDepartureOptions, type DepartureSort } from '../services/departureOptions';
import { formatMetric } from '../services/simulationApi';
import { StatusBadge } from './StatusBadge';

export function DepartureOptionsTable({ result, onReplay }: {
  result: DecisionRun;
  onReplay: (option: DecisionOption) => void;
}) {
  const [sort, setSort] = useState<DepartureSort>('time');
  const counts = departureOptionCounts(result.options);
  const best = displayedOption(result);
  const options = orderDepartureOptions(result.options, sort);

  return <section className="card departure-options" aria-labelledby="departure-options">
    <div className="departure-options-heading">
      <div><h3 id="departure-options" className="card-title">Tất cả phương án và đề xuất</h3>
        <p className="departure-muted">Hiển thị đủ {counts.total} phương án trong khoảng tìm kiếm. Các giờ đạt ngưỡng được xếp thứ tự đề xuất.</p>
      </div>
      <label className="departure-sort"><span className="form-label">Sắp xếp phương án</span>
        <select className="form-select" value={sort} onChange={event => setSort(event.target.value as DepartureSort)}>
          <option value="time">Giờ khởi hành tăng dần</option><option value="recommendation">Thứ tự đề xuất</option>
        </select>
      </label>
    </div>
    <div className="departure-options-counts" aria-label="Tổng hợp phương án">
      <span>Tất cả <strong>{counts.total}</strong></span>
      <span className="is-recommended">Được đề xuất <strong>{counts.recommended}</strong></span>
      <span>Không đạt <strong>{counts.rejected}</strong></span>
      <span>Thiếu dữ liệu <strong>{counts.incomplete}</strong></span>
    </div>
    {options.length ? <div className="table-container departure-options-scroll" role="region" aria-labelledby="departure-options" tabIndex={0}>
      <table className="tech-table departure-table">
        <thead><tr><th scope="col">Đề xuất</th><th scope="col">Khởi hành</th><th scope="col">Đến dự kiến</th>
          <th scope="col">Dự trữ nhỏ nhất</th><th scope="col">Vị trí giới hạn</th><th scope="col">Kết quả</th><th scope="col">Hành trình</th></tr></thead>
        <tbody>{options.map(option => {
          const preferred = option.feasible && option.rank === 1;
          const reference = !option.feasible && option.departure_at === best?.departure_at;
          const bridges = option.checks.filter(check => check.bridge_check);
          return <tr key={option.departure_at} className={preferred ? 'departure-picked' : undefined}>
            <td><span className={`departure-rank${preferred ? ' is-preferred' : option.feasible ? ' is-recommended' : ''}`}>
              {preferred ? 'Ưu tiên #1' : option.feasible ? option.rank ? `Đề xuất #${option.rank}` : 'Được đề xuất'
                : reference ? 'Tham khảo khi hoãn' : option.status === 'insufficient_data' ? 'Chưa xếp hạng' : 'Không đề xuất'}
            </span></td>
            <td>{formatDateTime(option.departure_at)}</td><td>{formatDateTime(option.eta_at)}</td>
            <td>{formatMetric(option.minimum_safety_margin_m, 'm')}</td><td>{option.bottleneck_name ?? '—'}</td>
            <td><StatusBadge type={option.status} label={decisionStatusLabel(option.status)} />
              {option.rejection_reason && <details className="departure-option-reason"><summary>Xem nguyên nhân</summary><p>{option.rejection_reason}</p></details>}
              {!!bridges.length && <details className="departure-option-reason"><summary>Kiểm tra cầu</summary>
                {bridges.map(check => <p key={check.waypoint}><strong>{check.waypoint}</strong> · {formatDateTime(check.arrival_at)} · {decisionStatusLabel(check.status)}<br />{check.reason}</p>)}
              </details>}
            </td>
            <td><button type="button" className="btn-secondary" disabled={!result.forecast_run_id} onClick={() => onReplay(option)}>Mô phỏng</button></td>
          </tr>;
        })}</tbody>
      </table>
    </div> : <p className="departure-muted">Chưa có phương án trong khoảng thời gian đã chọn.</p>}
  </section>;
}
