import { useEffect, useMemo } from 'react';
import { DoubleSide } from 'three';
import { ELEVATION_SCALE, stripGeometry, surfaceRows, type RiverLayout } from './geometry';

export function RiverBed({ layout }: { layout: RiverLayout }) {
  const geometry = useMemo(() => stripGeometry(layout, surfaceRows(layout), 7, (progress, column) => {
    const cross = (column - 3) / 3;
    const bed = layout.bed(progress);
    if (bed === null) return null;
    return { offset: layout.width(progress) * 1.08 * cross,
      y: bed * ELEVATION_SCALE + Math.abs(cross) ** 3 * 1.05 };
  }), [layout]);
  useEffect(() => () => geometry.dispose(), [geometry]);
  return <mesh geometry={geometry} receiveShadow><meshStandardMaterial color="#6c6350" roughness={0.94} side={DoubleSide} /></mesh>;
}
