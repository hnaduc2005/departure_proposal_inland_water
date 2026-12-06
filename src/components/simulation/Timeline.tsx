import { Clock, Pause, Play, RotateCcw } from 'lucide-react';
import { useEffect, useState } from 'react';
import type { SimulationPlayback } from '../../hooks/useSimulationPlayback';
import type { SimulationResult } from '../../types/simulation';
import { formatDuration, formatSimulationTime, parseSimulationDateTime, toSimulationDateTimeInput } from '../../services/simulationApi';
import { CONDITION_META } from './simulationStatus';

interface TimelineProps {
  result: SimulationResult;
  playback: SimulationPlayback;
  currentDistanceKm: number;
  blocked?: boolean;
  onSelectNode: (nodeId: string) => void;
}

const SPEEDS = [0.25, 0.5, 1, 2, 5, 10];

export function Timeline({ result, playback, currentDistanceKm, blocked = false, onSelectNode }: TimelineProps) {
  const [now, setNow] = useState(Date.now);
  useEffect(() => {
    const timer = window.setInterval(() => setNow(Date.now()), 1000);
    return () => window.clearInterval(timer);
  }, []);
  const currentTime = new Date(
    new Date(result.departureTime).getTime() + playback.elapsedMinutes * 60_000,
  ).toISOString();
  const start = Date.parse(result.departureTime);
  const end = Date.parse(result.eta);
  const canPlay = end > start;
  const withinJourney = (time: number) => canPlay && time >= start && time <= end;
  const seekTime = (timestamp: number) => {
    if (!withinJourney(timestamp)) return;
    playback.pause();
    playback.seek((timestamp - start) / (end - start));
  };
  const seekInput = (value: string) => {
    const timestamp = parseSimulationDateTime(value);
    if (timestamp >= Math.floor(start / 60_000) * 60_000 && timestamp <= end) seekTime(Math.max(start, timestamp));
  };

  return (
    <section className="sim-timeline-card">
      <div className="sim-timeline-header">
        <div><h3>Tiến trình mô phỏng</h3></div>
        <div className="sim-clock"><span>Thời gian mô phỏng</span><strong>{formatSimulationTime(currentTime)}</strong><small>{formatDuration(playback.elapsedMinutes)} đã trôi qua</small></div>
      </div>
      <div className="sim-track-scroll"><div className="sim-node-track" role="list" aria-label="Các node trên hành trình">
        <div className="sim-track-line"><span style={{ width: `${currentDistanceKm / result.totalDistanceKm * 100}%` }} /></div>
        <i className="sim-current-marker" style={{ left: `${currentDistanceKm / result.totalDistanceKm * 100}%` }} />
        {result.nodes.map((node) => {
          const passed = playback.elapsedMinutes >= node.cumulativeTravelTimeMinutes;
          const meta = CONDITION_META[node.status];
          const incoming = result.segments.find((segment) => segment.endNodeId === node.nodeId);
          const scope = incoming ? `Đánh giá đoạn ${incoming.name}` : 'Đánh giá tại điểm khởi hành';
          return (
            <button
              key={node.nodeId}
              type="button"
              role="listitem"
              className={`sim-track-node ${passed ? 'is-passed' : ''}`}
              style={{ left: `${node.distanceFromStartKm / result.totalDistanceKm * 100}%` }}
              onClick={() => { onSelectNode(node.nodeId); seekTime(Date.parse(node.arrivalTime)); }}
              title={`${node.name} · ${formatSimulationTime(node.arrivalTime)} · ${scope}: ${meta.label} · UKC ${node.ukcM?.toFixed(2) ?? '—'} m / yêu cầu ${node.requiredUKCM.toFixed(2)} m`}
            >
              <span style={{ borderColor: meta.color, background: passed ? meta.color : '#0d1d2a' }} />
              <small>{node.sequence === 1 ? 'Đầu' : node.sequence === result.nodes.length ? 'Đích' : String(node.sequence).padStart(2, '0')}</small>
              <em>{formatSimulationTime(node.arrivalTime)}</em>
            </button>
          );
        })}
      </div></div>
      <p className="sim-timeline-scope">Màu nút từ 02 đến Đích là kết quả đánh giá đoạn vừa đi qua, có xét cận dưới mực nước và squat. UKC tĩnh tại vị trí tàu được hiển thị riêng trên mặt cắt.</p>
      <div className="sim-playback-row">
        <div className="sim-playback-buttons">
          <button type="button" className="sim-play-button" disabled={!canPlay || blocked} title={blocked ? 'Tua về trước điểm dừng để phát lại' : undefined}
            onClick={playback.isPlaying ? playback.pause : playback.play} aria-label={playback.isPlaying ? 'Tạm dừng' : 'Phát'}>
            {playback.isPlaying ? <Pause size={17} /> : <Play size={17} />}
          </button>
          <button type="button" className="sim-icon-button" onClick={playback.reset} aria-label="Về đầu hành trình" title="Về đầu hành trình"><RotateCcw size={16} /></button>
        </div>
        <input
          className="sim-progress-range"
          type="range"
          min={0}
          max={1000}
          value={Math.round(playback.progress * 1000)}
          disabled={!canPlay}
          onChange={(event) => { playback.pause(); playback.seek(Number(event.target.value) / 1000); }}
          aria-label="Tiến độ mô phỏng"
        />
        <div className="sim-speed-control" aria-label="Tốc độ mô phỏng">
          {SPEEDS.map((speed) => <button key={speed} type="button" aria-pressed={playback.speed === speed} className={playback.speed === speed ? 'is-active' : ''} onClick={() => playback.setSpeed(speed)}>{speed}×</button>)}
        </div>
      </div>
      <div className="sim-timeline-date">
        <label><span>Ngày giờ mô phỏng (UTC+7)</span><input className="form-input" type="datetime-local" step={60}
          min={toSimulationDateTimeInput(result.departureTime)} max={toSimulationDateTimeInput(result.eta)}
          value={toSimulationDateTimeInput(currentTime)} disabled={!canPlay}
          onChange={(event) => seekInput(event.currentTarget.value)} /></label>
        <button type="button" className="btn-secondary" disabled={!withinJourney(now)}
          title={withinJourney(now) ? 'Về giờ hiện tại' : 'Giờ hiện tại nằm ngoài khoảng hành trình'}
          onClick={() => seekTime(Date.now())}><Clock size={15} /> Về hiện tại</button>
      </div>
    </section>
  );
}
