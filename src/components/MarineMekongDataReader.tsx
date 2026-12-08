import { useState } from 'react';
import Papa from 'papaparse';
import { FileSearch, X } from 'lucide-react';
import { decodeMarineDat, detectKind, summarizeDat, summarizeDelft, summarizeImportCsv, type MarineSummary } from '../services/marineMekongData';
import './MarineMekongDataReader.css';

const MAX_BYTES = 60 * 1024 * 1024;
const NOTICE = 'Chỉ đọc và hiển thị trên trình duyệt. Tệp không được tải lên máy chủ và không dùng trong dự báo, mô phỏng hay xếp hạng đề xuất.';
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

export interface MarineReaderState {
  summary: MarineSummary | null;
  reading: boolean;
  error: string;
  fileName: string;
}

/** Read-only state: the file stays in the browser and feeds no calculation. */
export function useMarineMekongReader() {
  const [state, setState] = useState<MarineReaderState>({ summary: null, reading: false, error: '', fileName: '' });
  const pick = async (file: File | undefined) => {
    if (!file) return;
    setState({ summary: null, reading: true, error: '', fileName: file.name });
    try { const summary = await readFile(file); setState({ summary, reading: false, error: '', fileName: file.name }); }
    catch (reason) { setState({ summary: null, reading: false, error: reason instanceof Error ? reason.message : 'Không đọc được tệp.', fileName: file.name }); }
  };
  const clear = () => setState({ summary: null, reading: false, error: '', fileName: '' });
  return { state, pick, clear };
}

/** Header button that opens the file picker directly. */
export function MarineMekongPickButton({ onPick, reading }: { onPick: (file: File | undefined) => void; reading: boolean }) {
  return <label className={`btn-secondary marine-reader-pick${reading ? ' is-disabled' : ''}`} title={NOTICE}>
    <input type="file" accept=".csv,.dat,.nc" disabled={reading} aria-label="Đọc dữ liệu marinemekong"
      onChange={event => { onPick(event.target.files?.[0]); event.target.value = ''; }} />
    <FileSearch size={16} aria-hidden="true" /> {reading ? 'Đang đọc…' : 'Đọc dữ liệu marinemekong'}
  </label>;
}

/** Result panel; renders nothing until a file has been picked. */
export function MarineMekongResultCard({ state, onClose }: { state: MarineReaderState; onClose: () => void }) {
  if (!state.reading && !state.summary && !state.error) return null;
  const { summary } = state;
  return <section className="card marine-reader" aria-labelledby="marine-reader-title" aria-busy={state.reading}>
    <div className="marine-reader-title-row">
      <h3 className="card-title" id="marine-reader-title"><FileSearch size={20} aria-hidden="true" /> {summary?.title ?? 'Dữ liệu tham khảo marinemekong'}</h3>
      <span className="departure-muted">{state.fileName}</span>
      <button type="button" className="marine-reader-clear" onClick={onClose} aria-label="Đóng dữ liệu marinemekong"><X size={16} aria-hidden="true" /></button>
    </div>
    <p className="marine-reader-notice" role="note">{NOTICE}</p>
    {state.reading && <p className="departure-muted" role="status">Đang đọc tệp…</p>}
    {state.error && <p className="settings-notice-error marine-reader-error" role="alert">{state.error}</p>}
    {summary && <div className="marine-reader-result">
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
