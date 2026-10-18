import { useCallback, useEffect, useRef, useState } from 'react';

const BASE_SIMULATION_MINUTES_PER_SECOND = 4;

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

export function useSimulationPlayback(totalMinutes: number): SimulationPlayback {
  const [elapsedMinutes, setElapsedMinutes] = useState(0);
  const [isPlaying, setIsPlaying] = useState(false);
  const [speed, setSpeedValue] = useState(1);
  const frameRef = useRef<number | null>(null);
  const lastTimeRef = useRef<number | null>(null);

  useEffect(() => {
    if (!isPlaying || totalMinutes <= 0) return undefined;

    const tick = (timestamp: number) => {
      const previous = lastTimeRef.current ?? timestamp;
      const deltaSeconds = Math.min((timestamp - previous) / 1000, 0.25);
      lastTimeRef.current = timestamp;
      setElapsedMinutes((current) => {
        const next = Math.min(
          totalMinutes,
          current + deltaSeconds * BASE_SIMULATION_MINUTES_PER_SECOND * speed,
        );
        if (next >= totalMinutes) setIsPlaying(false);
        return next;
      });
      frameRef.current = window.requestAnimationFrame(tick);
    };

    frameRef.current = window.requestAnimationFrame(tick);
    return () => {
      if (frameRef.current !== null) window.cancelAnimationFrame(frameRef.current);
      frameRef.current = null;
      lastTimeRef.current = null;
    };
  }, [isPlaying, speed, totalMinutes]);

  const play = useCallback(() => {
    setElapsedMinutes((current) => current >= totalMinutes ? 0 : current);
    setIsPlaying(true);
  }, [totalMinutes]);

  const pause = useCallback(() => setIsPlaying(false), []);

  const reset = useCallback(() => {
    setIsPlaying(false);
    setElapsedMinutes(0);
    lastTimeRef.current = null;
  }, []);

  const seek = useCallback((nextProgress: number) => {
    setElapsedMinutes(Math.max(0, Math.min(1, nextProgress)) * totalMinutes);
  }, [totalMinutes]);

  const setSpeed = useCallback((nextSpeed: number) => {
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
