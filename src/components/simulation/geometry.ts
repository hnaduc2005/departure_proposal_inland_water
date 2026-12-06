import * as THREE from 'three';
import { interpolateLevel } from '../../services/playbackHydrology';
import type { SimulationNodeDefinition, SimulationRoute, WaterSample } from '../../types/simulation';

// The scene exaggerates vertical scale independently of the geographic anchors.
export const ELEVATION_SCALE = 0.52;
export const ILLUSTRATIVE_WATER_Y = 0.65;
const UP = new THREE.Vector3(0, 1, 0);

export function hasCoordinates(latitude: number, longitude: number): boolean {
  return Number.isFinite(latitude) && Math.abs(latitude) <= 90 && Number.isFinite(longitude) && Math.abs(longitude) <= 180;
}

export function createRiverLayout(nodes: SimulationNodeDefinition[], reference?: SimulationRoute) {
  const first = nodes[0];
  const last = nodes[nodes.length - 1];
  const total = last.distanceFromStartKm;
  const latOrigin = (first.latitude + last.latitude) / 2;
  const lonOrigin = (first.longitude + last.longitude) / 2;
  const lonFactor = Math.cos(latOrigin * Math.PI / 180);
  const axis = new THREE.Vector2((last.longitude - first.longitude) * lonFactor, first.latitude - last.latitude);
  const extent = axis.length();
  const direction = axis.normalize();
  const mapScale = 118 / extent;
  const project = (latitude: number, longitude: number) => {
    const east = (longitude - lonOrigin) * lonFactor;
    const south = latOrigin - latitude;
    return new THREE.Vector3((east * direction.x + south * direction.y) * mapScale, 0,
      (south * direction.x - east * direction.y) * mapScale);
  };

  const chainages = nodes.map((node) => node.distanceFromStartKm / total);
  const anchors = nodes.map((node) => project(node.latitude, node.longitude));
  const points = anchors.flatMap((anchor, index) => {
    if (index === anchors.length - 1) return [anchor];
    const bend = anchor.clone().lerp(anchors[index + 1], 0.5);
    bend.z += Math.sin((index + 1) * 2.37) * 1.2;
    return [anchor, bend];
  });
  const curve = new THREE.CatmullRomCurve3(points);
  const referencePoints = reference?.geometry.map(([lat, lon]) => project(lat, lon));
  const referenceKm = reference?.geometryChainageKm;
  const bracket = (progress: number) => {
    const next = chainages.findIndex((value) => value > progress);
    const left = next === -1 ? chainages.length - 2 : Math.max(0, next - 1);
    const fraction = THREE.MathUtils.clamp((progress - chainages[left]) / (chainages[left + 1] - chainages[left]), 0, 1);
    return { left, fraction };
  };
  const point = (progress: number) => {
    if (referencePoints && referenceKm && referencePoints.length === referenceKm.length) {
      const km = THREE.MathUtils.clamp(progress, 0, 1) * total;
      const next = referenceKm.findIndex((value) => value > km);
      const i = next < 0 ? referenceKm.length - 2 : Math.max(0, next - 1);
      const fraction = (km - referenceKm[i]) / (referenceKm[i + 1] - referenceKm[i]);
      const result = referencePoints[i].clone().lerp(referencePoints[i + 1], fraction);
      if (progress < 0 || progress > 1) result.addScaledVector(referencePoints[i + 1].clone().sub(referencePoints[i]).normalize(),
        (progress < 0 ? progress : progress - 1) * 118);
      return result;
    }
    const { left, fraction } = bracket(progress);
    const parameter = (left + fraction) / (nodes.length - 1);
    const position = curve.getPoint(parameter);
    if (progress < 0 || progress > 1) {
      position.addScaledVector(curve.getTangent(parameter), (progress < 0 ? progress : progress - 1) * 118);
    }
    return position;
  };
  const frame = (progress: number) => {
    const tangent = point(progress + 0.0003).sub(point(progress - 0.0003)).normalize();
    return { point: point(progress), tangent, side: new THREE.Vector3().crossVectors(UP, tangent) };
  };
  const width = (progress: number) => {
    const { left, fraction } = bracket(progress);
    return THREE.MathUtils.lerp(nodes[left].riverWidthScene, nodes[left + 1].riverWidthScene, fraction) * 0.56
      + Math.sin(progress * 48) * 0.17 + Math.sin(progress * 119) * 0.08;
  };
  const bed = (progress: number) => {
    if (reference) return null; // The overview banks are illustrative, independent of soundings.
    const { left, fraction } = bracket(progress);
    return interpolateLevel(nodes[left].channelBedElevationM, nodes[left + 1].channelBedElevationM, fraction);
  };
  const waterLevel = (samples: WaterSample[], progress: number) => {
    if (progress < 0 || progress > 1) return null;
    const { left, fraction } = bracket(progress);
    return interpolateLevel(samples[left]?.[0] ?? null, samples[left + 1]?.[0] ?? null, fraction);
  };
  const waterY = (samples: WaterSample[], progress: number) => {
    const level = waterLevel(samples, progress);
    return level === null ? ILLUSTRATIVE_WATER_Y : level * ELEVATION_SCALE;
  };

  return { point, project, frame, width, bed, waterY, waterLevel, chainages };
}

export type RiverLayout = ReturnType<typeof createRiverLayout>;

export function surfaceRows(layout: RiverLayout, divisions = 160) {
  const rows = new Set([...layout.chainages, ...Array.from({ length: divisions + 1 }, (_, index) => index / divisions)]);
  for (let i = 1; i <= 24; i += 1) { rows.add(-i / 160); rows.add(1 + i / 160); }
  return [...rows].sort((a, b) => a - b);
}

export interface SurfaceVertex {
  offset: number;
  y: number;
  color?: THREE.Color;
}

export function stripGeometry(layout: RiverLayout, rows: number[], columns: number,
  vertex: (progress: number, column: number) => SurfaceVertex | null): THREE.BufferGeometry {
  const vertices: number[] = [];
  const uv: number[] = [];
  const colors: number[] = [];
  const indices: number[] = [];
  const valid: boolean[] = [];
  rows.forEach((progress) => {
    const { point, side } = layout.frame(progress);
    for (let column = 0; column < columns; column += 1) {
      const value = vertex(progress, column);
      valid.push(value !== null);
      const { offset, y, color } = value ?? { offset: 0, y: 0 };
      const turn = 1 - THREE.MathUtils.smoothstep(Math.abs(offset), 6, 26);
      vertices.push(point.x + side.x * offset * turn, y, point.z + THREE.MathUtils.lerp(-1, side.z, turn) * offset);
      uv.push(column / (columns - 1), progress);
      if (color) colors.push(color.r, color.g, color.b);
    }
  });
  for (let row = 0; row < rows.length - 1; row += 1) for (let col = 0; col < columns - 1; col += 1) {
    const a = row * columns + col;
    if ([a, a + 1, a + columns, a + columns + 1].every((i) => valid[i]))
      indices.push(a, a + columns, a + 1, a + 1, a + columns, a + columns + 1);
  }
  const result = new THREE.BufferGeometry();
  result.setAttribute('position', new THREE.Float32BufferAttribute(vertices, 3));
  result.setAttribute('uv', new THREE.Float32BufferAttribute(uv, 2));
  if (colors.length) result.setAttribute('color', new THREE.Float32BufferAttribute(colors, 3));
  result.setIndex(indices);
  result.computeVertexNormals();
  return result;
}

export function riverBankHeight(progress: number, side: number) {
  return 1.78 + Math.sin(progress * 43 + side) * 0.15 + Math.cos(progress * 97 - side) * 0.09;
}
