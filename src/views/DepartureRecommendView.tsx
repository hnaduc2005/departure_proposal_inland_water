import { useEffect, useState } from 'react';
import { ChevronDown, Compass, Play } from 'lucide-react';
import { StatusBadge } from '../components/StatusBadge';
import { VesselSource } from '../components/VesselSource';
import { VesselParametersForm } from '../components/VesselParametersForm';
import { DepartureOptionsTable } from '../components/DepartureOptionsTable';
import { MarineMekongPickButton, MarineMekongResultCard, useMarineMekongReader } from '../components/MarineMekongDataReader';
import { parseVesselParameters, sameVesselParameters, vesselParametersDraft, type VesselParametersDraft } from '../services/vesselParameters';
import { departureWindow, displayedOption, useSimulatedDepartures, type DepartureScenario } from '../hooks/useSimulatedDepartures';
import { decisionStatusLabel, formatDateTime, type DecisionOption, type DecisionRun, type SimulationDecisionRequest } from '../services/api';
import { openJourneySimulation } from '../services/journeyNavigation';
import { formatDuration, formatMetric, parseSimulationDateTime, simulationApi, toSimulationDateTimeInput } from '../services/simulationApi';
import type { SimulationConfig } from '../types/simulation';
import './DepartureRecommendView.css';

export function DepartureRecommendView({ scenario, onCompared }: { scenario: DepartureScenario | null; onCompared: (run: DecisionRun) => void }) {
  const [config, setConfig] = useState<SimulationConfig | null>(null);
  const [vesselId, setVesselId] = useState('');
  const [vesselDraft, setVesselDraft] = useState<VesselParametersDraft | null>(null);
  const [start, setStart] = useState('');
  const [end, setEnd] = useState('');
  const [step, setStep] = useState(30);
  const [ukc, setUkc] = useState('0.3');
  const [fill, setFill] = useState(true);
  const [checkBridges, setCheckBridges] = useState(false);
  const [deadline, setDeadline] = useState('');
  const [request, setRequest] = useState<SimulationDecisionRequest | null>(null);
  const [revision, setRevision] = useState(0);
  const [configAttempt, setConfigAttempt] = useState(0);
  const [error, setError] = useState('');
  const { result, running, error: comparisonError } = useSimulatedDepartures(request, revision);
  const marine = useMarineMekongReader();
  useEffect(() => { if (result) onCompared(result); }, [result, onCompared]);

  useEffect(() => {
    let active = true;
    simulationApi.getConfig().then(next => {
      if (!active) return;
      setError('');
      setConfig(next);
      const initial = scenario ?? next.defaults;
      if (!next.routes.some(row => row.id === initial.routeId) || !next.vessels.some(row => row.id === initial.vesselId)) {
        setError('Chưa có tuyến hoặc phương tiện phù hợp để mô phỏng.');
        return;
      }
      const query = departureWindow(initial);
      setVesselId(initial.vesselId);
      setVesselDraft(initial.vesselParameters ? vesselParametersDraft(initial.vesselParameters) : null);
      setStart(toSimulationDateTimeInput(query.search_start_at));
      setEnd(toSimulationDateTimeInput(query.search_end_at));
      setUkc(String(query.required_ukc_m));
      setFill(query.fill_bed_gaps);
      setCheckBridges(query.check_bridges === true);
      setStep(query.step_minutes);
      setRequest(query);
    }).catch(reason => { if (active) setError(reason instanceof Error ? reason.message : 'Không tải được cấu hình mô phỏng.'); });
    return () => { active = false; };
  }, [scenario, configAttempt]);

  const initial = scenario ?? config?.defaults;
  const vessel = config?.vessels.find(item => item.id === vesselId);
  const best = displayedOption(result);
  const assumedHeight = result?.options[0]?.checks.find(check => check.bridge_check?.airDraftAssumed)?.bridge_check?.airDraftM;
  const eligible = result?.options.filter(option => option.feasible).length ?? 0;
  const incomplete = result?.options.filter(option => option.status === 'insufficient_data').length ?? 0;
  const interpolated = result?.options.some(option => option.checks.some(check => check.constraint_basis === 'simulation_interpolated_bed'));
  const reason = result?.forecast?.unavailable_reason
    || result?.options.find(option => option.status === 'insufficient_data')?.rejection_reason
    || result?.options.find(option => option.status === 'rejected')?.rejection_reason;
  const verdict = running ? 'Đang so sánh…' : eligible ? `${eligible} phương án được đề xuất`
    : best || result?.status === 'no_feasible_option' ? 'Đề xuất hoãn khởi hành' : result ? 'Chưa đủ dữ liệu để chọn giờ' : 'Chưa đánh giá';
  const clear = () => { setRequest(null); setError(''); };

  function search() {
    if (!initial || !vessel || running) return;
    const from = parseSimulationDateTime(start), to = parseSimulationDateTime(end);
    if (!Number.isFinite(from) || !Number.isFinite(to) || to <= from || to - from > 48 * 3_600_000) {
      setError('Chọn khoảng thời gian lớn hơn 0 và tối đa 48 giờ.'); return;
    }
    if (Number(ukc) < 0.05 || Number(ukc) > 2 || !Number.isFinite(Number(ukc))) {
      setError('UKC yêu cầu phải từ 0,05 đến 2 m.'); return;
    }
    let vesselParameters;
    try { vesselParameters = parseVesselParameters(vesselDraft); }
    catch (reason) { setError((reason as Error).message); return; }
    const base = departureWindow(initial);
    const deadlineTime = deadline ? parseSimulationDateTime(deadline) : null;
    if (deadlineTime !== null && (!Number.isFinite(deadlineTime) || deadlineTime <= from)) {
      setError('Hạn cập bến phải sau giờ bắt đầu tìm kiếm.'); return;
    }
    const sameStart = start === toSimulationDateTimeInput(initial.departureTime);
    const forecast = config?.forecastRuns.find(item => item.id === initial.forecastRunId);
    const forecastStart = scenario?.forecastStart ?? forecast?.forecastStartTime;
    const forecastEnd = scenario?.forecastEnd ?? forecast?.forecastEndTime;
    const withinForecast = forecastStart && forecastEnd && from >= Date.parse(forecastStart) && from <= Date.parse(forecastEnd);
    setError('');
    setRequest({ ...base, vessel_id: vessel.id, vessel_parameters: vesselParameters, required_ukc_m: Number(ukc), fill_bed_gaps: fill,
      check_bridges: checkBridges, deadline_at: deadlineTime === null ? undefined : new Date(deadlineTime).toISOString(),
      forecast_run_id: sameStart || withinForecast ? base.forecast_run_id : undefined,
      context_version: vessel.id === initial.vesselId && fill === base.fill_bed_gaps && checkBridges === base.check_bridges
        && sameVesselParameters(vesselDraft, initial.vesselParameters) ? base.context_version : undefined,
      search_start_at: sameStart ? base.search_start_at : new Date(from).toISOString(),
      search_end_at: new Date(to).toISOString(), step_minutes: step });
    setRevision(n => n + 1);
  }

  function replay(option: DecisionOption) {
    if (!result?.forecast_run_id || !request) return;
    openJourneySimulation({ routeId: result.route_id, vesselId: result.vessel_id, forecastRunId: result.forecast_run_id,
      source: 'recommendation', vesselParameters: request.vessel_parameters,
      departureTime: option.departure_at, requiredUKC: request.required_ukc_m, fillBedGaps: request.fill_bed_gaps,
      checkBridges: request.check_bridges,
      speedStep: request.speed_step_kmh, contextVersion: option.checks[0]?.context_version ?? undefined });
  }

  return <div className="page-container departure-page">
    <header className="page-header"><div><h2 className="page-title">Đề xuất khởi hành</h2>
      <p className="page-subtitle">Châu Đốc → Cần Thơ</p></div></header>

    {(error || comparisonError) && <div className="card departure-error" role="alert">{error || comparisonError}
      {!config && <button className="btn-secondary" onClick={() => { setError(''); setConfigAttempt(n => n + 1); }}>Tải lại</button>}</div>}

    <section className={`card departure-result${best && !best.feasible ? ' departure-result-hold' : ''}`} aria-labelledby="departure-verdict">
      <div aria-live="polite" aria-busy={running}>
        <div className="departure-result-header">
          <div className="departure-verdict">
            <h3 id="departure-verdict">{verdict}</h3>
            {best?.status === 'caution' && <StatusBadge type="caution" label={decisionStatusLabel('caution')} />}
          </div>
          <div className="departure-actions">
            <MarineMekongPickButton onPick={file => void marine.pick(file)} reading={marine.state.reading} />
            <a className="btn-secondary" href="#departure-scenario">Đổi thông số</a>
            {best && <button type="button" className="btn-primary" onClick={() => replay(best)}>
              <Play size={16} aria-hidden="true" /> {best.feasible ? 'Mô phỏng ưu tiên #1' : 'Mô phỏng giờ tham khảo'}
            </button>}
          </div>
        </div>
        {result?.forecast?.mode === 'HISTORICAL' && <p className="departure-muted">Kịch bản tái dựng từ dữ liệu lịch sử.</p>}
        {result?.forecast && <p className="departure-muted">Mô hình: {result.forecast.model_name} · Dự báo từ {formatDateTime(result.forecast.forecast_start_at)} đến {formatDateTime(result.forecast.forecast_end_at)}.</p>}
        {!request && config && !error && <p className="departure-muted">Bấm Tính đề xuất để đánh giá kịch bản đã chọn.</p>}
        {assumedHeight != null && <p className="departure-muted">Chiều cao tàu và hàng trên mặt nước dùng để kiểm tra cầu: {assumedHeight} m (giả lập).</p>}
        {!best && result && <p className="departure-muted">{reason ?? 'Chưa tính đủ mực nước và độ sâu trên toàn tuyến.'}</p>}
        {result && <dl className="departure-metrics">
          {best && <>
            <div><dt>{best.feasible ? 'Ưu tiên #1' : 'Giờ gần đạt ngưỡng nhất'}</dt><dd>{formatDateTime(best.departure_at)}</dd></div>
            <div><dt>Đến dự kiến</dt><dd>{formatDateTime(best.eta_at)}<small>{formatDuration(best.duration_minutes)}</small></dd></div>
            <div><dt>Dự trữ nhỏ nhất</dt><dd>{formatMetric(best.minimum_safety_margin_m, 'm')}
              {best.bottleneck_name && <small>{best.bottleneck_name}</small>}</dd></div>
          </>}
          <div><dt>Giờ đạt ngưỡng</dt><dd>{eligible}/{result.options.length}{incomplete > 0 && <small>{incomplete} giờ thiếu dữ liệu</small>}</dd></div>
        </dl>}
      </div>

      {result && <details className="departure-basis">
        <summary>
          <span>Cơ sở đề xuất</span>
          <ChevronDown size={18} aria-hidden="true" />
        </summary>
        <div className="departure-basis-content">
          <p>Kiểm tra khoảng hở dưới đáy tàu (UKC) theo cận dưới mực nước dự báo dọc tuyến.</p>
          {best && <p>{best.feasible
            ? 'Xếp hạng các giờ đạt ngưỡng theo thời gian chờ, thời gian đi và dự trữ UKC.'
            : 'Chọn giờ tham khảo có mức thiếu hụt nhỏ nhất tại đoạn bất lợi nhất.'}</p>}
          {interpolated && <p>Mô phỏng dùng đáy nội suy ở đoạn thiếu điểm đo.</p>}
          {config?.routes[0]?.surveyIntegration && <p>Độ phủ đáy có điểm đo gần tuyến: {config.routes[0].surveyIntegration.coveragePercent.toFixed(1)}% lý trình.
            {config.routes[0].surveyIntegration.bedMatchingMethod === 'VESSEL_CORRIDOR_TIN'
              ? 'Đáy đánh giá được ghép TIN theo bề ngang và chiều dài của tàu đang xét.'
              : 'Đáy đánh giá lấy điểm nông nhất trong vùng tra cứu quanh tuyến.'}</p>}
        </div>
      </details>}
    </section>

    <MarineMekongResultCard state={marine.state} onClose={marine.clear} />

    {result && <DepartureOptionsTable result={result} onReplay={replay} />}

    <form id="departure-scenario" className="card" onSubmit={event => { event.preventDefault(); search(); }} noValidate>
      <h3 className="card-title">Kịch bản mô phỏng</h3>
      <div className="departure-fields">
        <label className="form-group departure-vessel"><span className="form-label">Phương tiện</span><select className="form-select" value={vesselId} onChange={e => {
          clear(); setVesselId(e.target.value); setVesselDraft(null); setUkc(String(config?.vessels.find(v => v.id === e.target.value)?.requiredUKCM ?? 0.3));
        }}>{config?.vessels.map(v => <option key={v.id} value={v.id}>{v.name} · mớn {v.draftM} m</option>)}</select></label>
        <label className="form-group departure-date"><span className="form-label">Bắt đầu (UTC+7)</span><input className="form-input" type="datetime-local" value={start} onChange={e => {
          clear(); const span = parseSimulationDateTime(end) - parseSimulationDateTime(start);
          const from = parseSimulationDateTime(e.target.value);
          if (Number.isFinite(from)) setEnd(toSimulationDateTimeInput(new Date(from + (span > 0 && span <= 48 * 3_600_000 ? span : 12 * 3_600_000)).toISOString()));
          setStart(e.target.value);
        }} /></label>
        <label className="form-group departure-date"><span className="form-label">Kết thúc (UTC+7)</span><input className="form-input" type="datetime-local" value={end} onChange={e => { clear(); setEnd(e.target.value); }} /></label>
        <label className="form-group departure-date"><span className="form-label">Hạn cập bến (UTC+7, tùy chọn)</span><input className="form-input" type="datetime-local" value={deadline} onChange={e => { clear(); setDeadline(e.target.value); }} /></label>
        <label className="form-group"><span className="form-label">UKC yêu cầu (m)</span><input className="form-input" type="number" min=".05" max="2" step=".05" value={ukc} onChange={e => { clear(); setUkc(e.target.value); }} /></label>
        <label className="form-group"><span className="form-label">Bước so sánh</span><select className="form-select" value={step} onChange={e => { clear(); setStep(Number(e.target.value)); }}>
          {[15, 30, 60].map(n => <option key={n} value={n}>{n} phút</option>)}</select></label>
        <div className="departure-actions">
          <label className="departure-check"><input type="checkbox" checked={fill} onChange={e => { clear(); setFill(e.target.checked); }} /> Nội suy đáy ở đoạn thiếu</label>
          <label className="departure-check"><input type="checkbox" checked={checkBridges} onChange={e => { clear(); setCheckBridges(e.target.checked); }} /> Tính tĩnh không cầu giả lập</label>
          <button type="submit" className="btn-primary" disabled={!vessel || running}>
            <Compass size={17} aria-hidden="true" />{running ? 'Đang tính…' : 'Tính đề xuất'}
          </button>
        </div>
      </div>
      <VesselParametersForm vessel={vessel} value={vesselDraft} onChange={value => { clear(); setVesselDraft(value); }} disabled={running} />
      {!vesselDraft && <VesselSource url={vessel?.sourceUrl} note={vessel?.sourceNote} />}
    </form>


  </div>;
}
