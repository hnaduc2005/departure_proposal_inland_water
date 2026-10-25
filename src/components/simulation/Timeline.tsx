import { Pause, Play, RotateCcw } from 'lucide-react';
import type { SimulationPlayback } from '../../hooks/useSimulationPlayback';
import type { SimulationResult } from '../../types/simulation';
import { formatDuration, formatSimulationTime } from '../../services/simulationApi';
import { CONDITION_META } from './simulationStatus';

interface TimelineProps {
  result: SimulationResult;
  playback: SimulationPlayback;
  currentDistanceKm: number;
  onSelectNode: (nodeId: string) => void;
}

const SPEEDS = [1, 2, 5, 10];

export function Timeline({ result, playback, currentDistanceKm, onSelectNode }: TimelineProps) {
  const currentTime = new Date(
    new Date(result.departureTime).getTime() + playback.elapsedMinutes * 60_000,
  ).toISOString();

  return (
    <section className="sim-timeline-card">
      <div className="sim-timeline-header">
        <div><span className="sim-eyebrow">Timeline</span><h3>Tiến trình mô phỏng</h3></div>
        <div className="sim-clock"><span>Thời gian mô phỏng</span><strong>{formatSimulationTime(currentTime)}</strong><small>{formatDuration(playback.elapsedMinutes)} đã trôi qua</small></div>
      </div>
      <div className="sim-track-scroll"><div className="sim-node-track" role="list" aria-label="Các node trên hành trình">
        <div className="sim-track-line"><span style={{ width: `${currentDistanceKm / result.totalDistanceKm * 100}%` }} /></div>
        <i className="sim-current-marker" style={{ left: `${currentDistanceKm / result.totalDistanceKm * 100}%` }} />
        {result.nodes.map((node) => {
          const passed = playback.elapsedMinutes >= node.cumulativeTravelTimeMinutes;
          const meta = CONDITION_META[node.status];
          return (
            <button
              key={node.nodeId}
              type="button"
              role="listitem"
              className={`sim-track-node ${passed ? 'is-passed' : ''}`}
              style={{ left: `${node.distanceFromStartKm / result.totalDistanceKm * 100}%` }}
              onClick={() => onSelectNode(node.nodeId)}
              title={`${node.name} · ${formatSimulationTime(node.arrivalTime)}`}
            >
              <span style={{ borderColor: meta.color, background: passed ? meta.color : '#0d1d2a' }} />
              <small>{node.sequence === 1 ? 'Start' : node.sequence === result.nodes.length ? 'Đích' : String(node.sequence).padStart(2, '0')}</small>
              <em>{formatSimulationTime(node.arrivalTime)}</em>
            </button>
          );
        })}
      </div></div>
      <div className="sim-playback-row">
        <div className="sim-playback-buttons">
          <button type="button" className="sim-play-button" onClick={playback.isPlaying ? playback.pause : playback.play} aria-label={playback.isPlaying ? 'Tạm dừng' : 'Phát'}>
            {playback.isPlaying ? <Pause size={17} /> : <Play size={17} />}
          </button>
          <button type="button" className="sim-icon-button" onClick={playback.reset} aria-label="Chạy lại"><RotateCcw size={16} /></button>
        </div>
        <input
          className="sim-progress-range"
          type="range"
          min={0}
          max={1000}
          value={Math.round(playback.progress * 1000)}
          onChange={(event) => playback.seek(Number(event.target.value) / 1000)}
          aria-label="Tiến độ mô phỏng"
        />
        <div className="sim-speed-control" aria-label="Tốc độ mô phỏng">
          {SPEEDS.map((speed) => <button key={speed} type="button" className={playback.speed === speed ? 'is-active' : ''} onClick={() => playback.setSpeed(speed)}>{speed}x</button>)}
        </div>
      </div>
    </section>
  );
}
