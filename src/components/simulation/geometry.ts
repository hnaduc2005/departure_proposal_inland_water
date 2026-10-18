import * as THREE from 'three';
import type { Position3D, SimulationNodeDefinition } from '../../types/simulation';

export function toVector(position: Position3D, yOffset = 0): THREE.Vector3 {
  return new THREE.Vector3(position.x, position.y + yOffset, position.z);
}

export function createRouteCurve(nodes: SimulationNodeDefinition[]): THREE.CatmullRomCurve3 {
  return new THREE.CatmullRomCurve3(
    nodes.map((node) => toVector(node.position3D)),
    false,
    'catmullrom',
    0.35,
  );
}

export function createRibbonGeometry(
  curve: THREE.CatmullRomCurve3,
  halfWidth: number | ((progress: number) => number),
  yOffset = 0,
  divisions = 160,
): THREE.BufferGeometry {
  const vertices: number[] = [];
  const uvs: number[] = [];
  const indices: number[] = [];
  const up = new THREE.Vector3(0, 1, 0);

  for (let index = 0; index <= divisions; index += 1) {
    const t = index / divisions;
    const point = curve.getPointAt(t);
    const tangent = curve.getTangentAt(t).normalize();
    const side = new THREE.Vector3().crossVectors(up, tangent).normalize();
    const width = typeof halfWidth === 'function' ? halfWidth(t) : halfWidth;
    const left = point.clone().addScaledVector(side, width);
    const right = point.clone().addScaledVector(side, -width);
    left.y += yOffset;
    right.y += yOffset;
    vertices.push(left.x, left.y, left.z, right.x, right.y, right.z);
    uvs.push(0, t * 8, 1, t * 8);

    if (index < divisions) {
      const offset = index * 2;
      indices.push(offset, offset + 2, offset + 1, offset + 2, offset + 3, offset + 1);
    }
  }

  const geometry = new THREE.BufferGeometry();
  geometry.setAttribute('position', new THREE.Float32BufferAttribute(vertices, 3));
  geometry.setAttribute('uv', new THREE.Float32BufferAttribute(uvs, 2));
  geometry.setIndex(indices);
  geometry.computeVertexNormals();
  return geometry;
}
