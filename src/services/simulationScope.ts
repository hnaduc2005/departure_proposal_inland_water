import type { Station } from './api';
import type { SimulationRoute } from '../types/simulation';

export const SIMULATION_ROUTE_ID = 'r1';
export const SIMULATION_ROUTE_NAME = 'Châu Đốc → Cần Thơ';
const ENDPOINT_STATIONS = ['cd', 'ct'];

export function simulationStations(stations: Station[]): Station[] {
  return ENDPOINT_STATIONS.flatMap((id) => stations.filter((station) => station.id === id && station.active));
}

/** Display filter only: nearby landmarks between route endpoints, not navigation eligibility. */
export function landmarksOnSimulationRoute<T extends { latitude: number; longitude: number }>(
  landmarks: T[], route: Pick<SimulationRoute, 'geometry'>, radiusM = 2000,
): T[] {
  const geometry = route.geometry;
  if (geometry.length < 2) return [];
  const latOrigin = geometry.reduce((sum, [lat]) => sum + lat, 0) / geometry.length;
  const lonOrigin = geometry[0][1];
  const longitudeM = 111_195 * Math.cos(latOrigin * Math.PI / 180);
  const project = (lat: number, lon: number) => [(lon - lonOrigin) * longitudeM, (lat - latOrigin) * 111_195];
  const points = geometry.map(([lat, lon]) => project(lat, lon));
  return landmarks.filter(({ latitude, longitude }) => {
    if (!Number.isFinite(latitude) || !Number.isFinite(longitude)) return false;
    const [x, y] = project(latitude, longitude);
    let nearestDistance = Infinity;
    let nearestSegment = -1;
    let nearestFraction = 0;
    for (let i = 0; i < points.length - 1; i += 1) {
      const [ax, ay] = points[i];
      const [bx, by] = points[i + 1];
      const dx = bx - ax;
      const dy = by - ay;
      const lengthSquared = dx * dx + dy * dy;
      if (lengthSquared === 0) continue;
      const rawFraction = ((x - ax) * dx + (y - ay) * dy) / lengthSquared;
      const fraction = Math.max(0, Math.min(1, rawFraction));
      const distance = Math.hypot(x - ax - fraction * dx, y - ay - fraction * dy);
      if (distance < nearestDistance) {
        nearestDistance = distance;
        nearestSegment = i;
        nearestFraction = rawFraction;
      }
    }
    const outsideEndpoints = nearestSegment === 0 && nearestFraction < 0
      || nearestSegment === points.length - 2 && nearestFraction > 1;
    return nearestSegment >= 0 && !outsideEndpoints && nearestDistance <= radiusM;
  });
}
