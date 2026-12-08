import { useRef, useState } from 'react';
import Papa from 'papaparse';
import { FileSearch, X } from 'lucide-react';
import { decodeMarineDat, detectKind, summarizeDat, summarizeDelft, summarizeImportCsv, type MarineSummary } from '../services/marineMekongData';
import './MarineMekongDataReader.css';

const MAX_BYTES = 60 * 1024 * 1024;
const number = (value: number | null, digits = 2) => value === null ? '—' : value.toLocaleString('vi-VN', { maximumFractionDigits: digits });

async function readFile(file: File): Promise<MarineSummary> {
  const kind = detectKind(file.name);
  if (!kind) throw new Error('Chỉ hỗ trợ tệp .csv, .dat hoặc .nc tải từ marinemekong.com.');
  if (file.size > MAX_BYTES) throw new Error('Tệp lớn hơn 60 MB.');
  if (kind === 'csv') {
    const parsed = Papa.parse<Record<string, string>>(await file.text(), { header: true, skipEmptyLines: 'greedy' });
    if (parsed.errors.length) throw new Error(`CSV lỗi ở dòng ${(parsed.errors[0].row ?? 0) + 2}: ${parsed.errors[0].message}`);
    return summarizeImportCsv(parsed.data, file.name);
  }
  if (kind === 'dat') return summarizeDat(await decodeMarineDat(await file.text()), file.name);
  return summarizeDelft(await file.arrayBuffer(), file.name);
}

/** Read-only viewer: the file stays in the browser and feeds no calculation. */
export function MarineMekongDataReader() {
  const input = useRef<HTMLInputElement>(null);
  const [summary, setSummary] = useState<MarineSummary | null>(null);
  const [reading, setReading] = useState(false);
  const [error, setError] = useState('');

  const pick = async (file: File | undefined) => {
    if (!file) return;
    setReading(true); setError(''); setSummary(null);
    try { setSummary(await readFile(file)); }
    catch (reason) { setError(reason instanceof Error ? reason.message : 'Không đọc được tệp.'); }
    finally { setReading(false); if (input.current) input.current.value = ''; }
  };

  return <section className="card marine-reader" aria-labelledby="marine-reader-title" aria-busy={reading}>
    <div className="marine-reader-heading">
      <div>
        <h3 className="card-title" id="marine-reader-title"><FileSearch size={20} aria-hidden="true" /> Đọc dữ liệu tham khảo marinemekong</h3>
        <p className="departure-muted">Xem nhanh tệp tải từ marinemekong.com: CSV đã chuẩn hóa, lưới .dat (dòng chảy, gió, sóng) hoặc Delft3D .nc.</p>
      </div>
      <label className="btn-secondary marine-reader-pick">
        <input ref={input} type="file" accept=".csv,.dat,.nc" onChange={event => void pick(event.target.files?.[0])} disabled={reading} />
        {reading ? 'Đang đọc…' : 'Chọn tệp'}
      </label>
    </div>
    <p className="marine-reader-notice" role="note">Chỉ đọc và hiển thị trên trình duyệt. Tệp không được tải lên máy chủ và không dùng trong dự báo, mô phỏng hay xếp hạng đề xuất.</p>
    {error && <p className="settings-notice-error marine-reader-error" role="alert">{error}</p>}
    {summary && <div className="marine-reader-result">
      <div className="marine-reader-title-row">
        <strong>{summary.title}</strong><span className="departure-muted">{summary.fileName}</span>
        <button type="button" className="marine-reader-clear" onClick={() => setSummary(null)} aria-label="Đóng kết quả"><X size={16} aria-hidden="true" /></button>
      </div>
      <dl className="marine-reader-facts">{summary.facts.map(fact => <div key={fact.label}><dt>{fact.label}</dt><dd>{fact.value}</dd></div>)}</dl>
      {summary.points.length > 0 && <div className="table-container" role="region" aria-label="Giá trị tại các điểm trên tuyến" tabIndex={0}>
        <table className="tech-table">
          <thead><tr><th scope="col">Điểm</th><th scope="col">Đại lượng</th><th scope="col">Khoảng cách (km)</th>
            <th scope="col">Số mốc</th><th scope="col">Nhỏ nhất</th><th scope="col">Trung bình</th><th scope="col">Lớn nhất</th></tr></thead>
          <tbody>{summary.points.map(point => <tr key={`${point.name}-${point.label}`}>
            <td>{point.name}</td><td>{point.label}{point.rows ? ` (${point.unit})` : ''}</td><td>{number(point.distanceKm)}</td>
            <td>{point.rows}</td><td>{number(point.min)}</td><td>{number(point.mean)}</td><td>{number(point.max)}</td>
          </tr>)}</tbody>
        </table>
      </div>}
      {summary.warnings.length > 0 && <ul className="marine-reader-warnings">{summary.warnings.map(text => <li key={text}>{text}</li>)}</ul>}
    </div>}
  </section>;
}
