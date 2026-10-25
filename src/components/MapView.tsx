import React, { useEffect, useRef, useState } from 'react';
import L from 'leaflet';
import { loadWaterwayNetwork, type ParsedWaterwayData, type MapPointNode } from '../services/csvLoader';

interface MapViewProps {
  height?: string;
  miniMap?: boolean;
  onNodeClick?: (node: MapPointNode) => void;
  selectedNodeId?: string;
}

export const MapView: React.FC<MapViewProps> = ({
  height = '500px',
  miniMap = false,
  onNodeClick,
  selectedNodeId,
}) => {
  const mapContainerRef = useRef<HTMLDivElement | null>(null);
  const mapInstanceRef = useRef<L.Map | null>(null);
  const [data, setData] = useState<ParsedWaterwayData | null>(null);
  const [loading, setLoading] = useState<boolean>(true);

  useEffect(() => {
    loadWaterwayNetwork().then((parsedData) => {
      setData(parsedData);
      setLoading(false);
    });
  }, []);

  useEffect(() => {
    const container = mapContainerRef.current;
    if (!container) return;

    // Leaflet caches the container dimensions. Keep raster tiles and vector
    // overlays on the same pixel origin when the dashboard layout is resized.
    const resizeObserver = new ResizeObserver(() => {
      mapInstanceRef.current?.invalidateSize({ animate: false, pan: false });
    });

    resizeObserver.observe(container);

    return () => {
      resizeObserver.disconnect();
      mapInstanceRef.current?.remove();
      mapInstanceRef.current = null;
    };
  }, []);

  useEffect(() => {
    if (!mapContainerRef.current || loading || !data) return;

    if (!mapInstanceRef.current) {
      // Center around Mekong Delta (Tân Châu / Long Xuyên / Cần Thơ)
      const map = L.map(mapContainerRef.current, {
        center: [10.45, 105.5],
        zoom: miniMap ? 8 : 9,
        zoomControl: !miniMap,
        attributionControl: !miniMap,
      });

      // CartoDB Positron Light Vector Map Tiles (Academic Clean Light)
      L.tileLayer('https://{s}.basemaps.cartocdn.com/light_all/{z}/{x}/{y}{r}.png', {
        maxZoom: 18,
        subdomains: 'abcd',
      }).addTo(map);

      mapInstanceRef.current = map;

      // Wait until the card has completed layout before fixing Leaflet's
      // initial pixel origin, otherwise paths can appear offset from tiles.
      requestAnimationFrame(() => {
        map.invalidateSize({ animate: false, pan: false });
      });
    }

    const map = mapInstanceRef.current;

    // Clear previous layers if any
    map.eachLayer((layer) => {
      if (!(layer instanceof L.TileLayer)) {
        map.removeLayer(layer);
      }
    });

    // Render River Polylines from CSV
    data.rivers.forEach((river) => {
      if (river.coordinates.length < 2) return;

      let color = '#0284C7'; // Main Mekong Sông Tiền blue
      if (river.name.includes('Bassac') || river.name.includes('Hậu')) {
        color = '#0284C7'; // Sông Hậu
      } else if (river.name.includes('Vàm Nao')) {
        color = '#D97706'; // Vàm Nao Amber
      }

      const polyline = L.polyline(river.coordinates, {
        color,
        weight: miniMap ? 2.5 : 3.5,
        opacity: 0.85,
      }).addTo(map);

      polyline.bindTooltip(`${river.name} (${river.type})`, { sticky: true });
    });

    // Custom Icon for Stations (5 trạm)
    const stationIcon = L.divIcon({
      className: 'custom-station-icon',
      html: `<div style="
        width: 22px; 
        height: 22px; 
        background: #16A34A; 
        border: 3px solid #FFFFFF; 
        border-radius: 50%; 
        box-shadow: 0 2px 6px rgba(22,163,74,0.5);
      "></div>`,
      iconSize: [22, 22],
      iconAnchor: [11, 11],
    });

    // Custom Icon for Ports (4 cảng)
    const portIcon = L.divIcon({
      className: 'custom-port-icon',
      html: `<div style="
        width: 18px; 
        height: 18px; 
        background: #D97706; 
        border: 2px solid #FFFFFF; 
        border-radius: 4px; 
        box-shadow: 0 2px 6px rgba(217,119,6,0.5);
      "></div>`,
      iconSize: [18, 18],
      iconAnchor: [9, 9],
    });

    // Render 5 Stations
    data.stations.forEach((st) => {
      const marker = L.marker([st.lat, st.lng], { icon: stationIcon }).addTo(map);
      marker.bindPopup(`
        <div style="font-size: 0.875rem; color: #0F172A;">
          <strong style="color: #16A34A;">Trạm quan trắc: ${st.name}</strong><br/>
          <span>Mã trạm: ${st.stationCode || 'N/A'}</span><br/>
          <span>Tọa độ: ${st.lat.toFixed(4)}, ${st.lng.toFixed(4)}</span>
        </div>
      `);

      marker.on('click', () => {
        if (onNodeClick) onNodeClick(st);
      });
    });

    // Render Ports
    data.ports.forEach((pt) => {
      const marker = L.marker([pt.lat, pt.lng], { icon: portIcon }).addTo(map);
      marker.bindPopup(`
        <div style="font-size: 0.875rem; color: #0F172A;">
          <strong style="color: #D97706;">Cảng đường thủy: ${pt.name}</strong><br/>
          <span>Tọa độ: ${pt.lat.toFixed(4)}, ${pt.lng.toFixed(4)}</span>
        </div>
      `);

      marker.on('click', () => {
        if (onNodeClick) onNodeClick(pt);
      });
    });

  }, [loading, data, miniMap, onNodeClick, selectedNodeId]);

  return (
    <div className="map-view" style={{ position: 'relative', width: '100%', height }}>
      {loading && (
        <div style={{
          position: 'absolute',
          inset: 0,
          backgroundColor: 'rgba(248, 250, 252, 0.85)',
          zIndex: 1000,
          display: 'flex',
          alignItems: 'center',
          justifyContent: 'center',
          color: 'var(--text-secondary)',
          fontSize: '0.875rem'
        }}>
          Đang nạp mạng sông từ file CSV...
        </div>
      )}
      <div ref={mapContainerRef} style={{ width: '100%', height: '100%', borderRadius: 'var(--radius-md)' }} />
      
      {!miniMap && (
        <div className="map-legend" style={{
          position: 'absolute',
          bottom: '16px',
          left: '16px',
          zIndex: 999,
          backgroundColor: 'rgba(255, 255, 255, 0.95)',
          backdropFilter: 'blur(8px)',
          border: '1px solid var(--border-color)',
          borderRadius: 'var(--radius-sm)',
          padding: '10px 14px',
          fontSize: '0.75rem',
          color: 'var(--text-primary)',
          boxShadow: '0 2px 8px rgba(0, 0, 0, 0.08)',
          display: 'flex',
          flexDirection: 'column',
          gap: '6px'
        }}>
          <div style={{ fontWeight: 700, textTransform: 'uppercase', color: 'var(--text-secondary)' }}>Chú giải (Legend)</div>
          <div style={{ display: 'flex', alignItems: 'center', gap: '8px' }}>
            <span style={{ width: '12px', height: '12px', borderRadius: '50%', backgroundColor: '#16A34A', display: 'inline-block' }}></span>
            <span>Trạm quan trắc (5 trạm chính)</span>
          </div>
          <div style={{ display: 'flex', alignItems: 'center', gap: '8px' }}>
            <span style={{ width: '12px', height: '12px', borderRadius: '2px', backgroundColor: '#D97706', display: 'inline-block' }}></span>
            <span>Cảng / Nút mục tiêu</span>
          </div>
          <div style={{ display: 'flex', alignItems: 'center', gap: '8px' }}>
            <span style={{ width: '16px', height: '3.5px', backgroundColor: '#0284C7', display: 'inline-block' }}></span>
            <span>Tuyến sông Tiền / Sông Hậu (CSV Network)</span>
          </div>
        </div>
      )}
    </div>
  );
};
