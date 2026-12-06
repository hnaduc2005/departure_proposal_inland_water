import { useCallback, useEffect, useRef, useState } from 'react';
import { advancePlayback, playbackLimit } from '../services/simulationSafety';

export interface SimulationPlayback {
  elapsedMinutes: number;
  progress: number;
  isPlaying: boolean;
  speed: number;
  play: () => void;
  pause: () => void;
  reset: () => void;
  seek: (progress: number) => void;
  setSpeed: (speed: number) => void;
}

export function useSimulationPlayback(totalMinutes: number, stopAtMinutes: number | null = null): SimulationPlayback {
  const [elapsedMinutes, setElapsedMinutes] = useState(0);
  const [isPlaying, setIsPlaying] = useState(false);
  const [speed, setSpeedValue] = useState(1);
  const frameRef = useRef<number | null>(null);
  const elapsedRef = useRef(0);
  const limit = playbackLimit(totalMinutes, stopAtMinutes);

  useEffect(() => {
    if (elapsedRef.current >= limit) {
      elapsedRef.current = limit;
      setElapsedMinutes(limit);
      setIsPlaying(false);
    }
  }, [limit]);

  useEffect(() => {
    if (!isPlaying || totalMinutes <= 0) return undefined;

    let lastFrame: number | null = null;
    let lastUpdate = 0;
    const tick = (timestamp: number) => {
      const previous = lastFrame ?? timestamp;
      const deltaSeconds = (timestamp - previous) / 1000;
      lastFrame = timestamp;
      const next = advancePlayback(elapsedRef.current, deltaSeconds, speed, limit);
      elapsedRef.current = next;
      if (timestamp - lastUpdate >= 42 || next >= limit) {
        setElapsedMinutes(next);
        lastUpdate = timestamp;
      }
      if (next >= limit) { setIsPlaying(false); return; }
      frameRef.current = window.requestAnimationFrame(tick);
    };

    frameRef.current = window.requestAnimationFrame(tick);
    return () => {
      if (frameRef.current !== null) window.cancelAnimationFrame(frameRef.current);
      frameRef.current = null;
    };
  }, [isPlaying, speed, totalMinutes, limit]);

  const play = useCallback(() => {
    if (totalMinutes <= 0) return;
    if (stopAtMinutes !== null && elapsedRef.current >= limit) return;
    if (elapsedRef.current >= totalMinutes) {
      elapsedRef.current = 0;
      setElapsedMinutes(0);
    }
    setIsPlaying(true);
  }, [totalMinutes, stopAtMinutes, limit]);

  const pause = useCallback(() => {
    setIsPlaying(false);
    setElapsedMinutes(elapsedRef.current);
  }, []);

  const reset = useCallback(() => {
    setIsPlaying(false);
    setElapsedMinutes(0);
    elapsedRef.current = 0;
  }, []);

  const seek = useCallback((nextProgress: number) => {
    if (!Number.isFinite(nextProgress)) return;
    setIsPlaying(false);
    elapsedRef.current = Math.min(limit, Math.max(0, Math.min(1, nextProgress)) * totalMinutes);
    setElapsedMinutes(elapsedRef.current);
  }, [totalMinutes, limit]);

  const setSpeed = useCallback((nextSpeed: number) => {
    if (!Number.isFinite(nextSpeed) || nextSpeed <= 0) return;
    setSpeedValue(nextSpeed);
  }, []);

  return {
    elapsedMinutes,
    progress: totalMinutes > 0 ? Math.min(1, elapsedMinutes / totalMinutes) : 0,
    isPlaying,
    speed,
    play,
    pause,
    reset,
    seek,
    setSpeed,
  };
}
