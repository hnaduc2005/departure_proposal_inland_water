import Papa from 'papaparse';

export interface RiverSegment {
  id: string;
  name: string;
  type: string;
  coordinates: [number, number][]; // [lat, lng] array for Leaflet
}

export interface MapPointNode {
  id: string;
  name: string;
  type: 'tram_nghien_cuu' | 'cang' | 'node';
  lat: number;
  lng: number;
  stationCode?: string;
  riverName?: string;
  currentWaterLevel?: number;
}

export interface ParsedWaterwayData {
  rivers: RiverSegment[];
  stations: MapPointNode[];
  ports: MapPointNode[];
}

let cachedData: ParsedWaterwayData | null = null;

export async function loadWaterwayNetwork(): Promise<ParsedWaterwayData> {
  if (cachedData) {
    return cachedData;
  }

  try {
    const response = await fetch('/map/toa_do_mang_song_cang_tram_nghien_cuu.csv');
    if (!response.ok) {
      throw new Error(`HTTP error status ${response.status}`);
    }
    const csvText = await response.text();

    const parsed = Papa.parse<any>(csvText, {
      header: true,
      skipEmptyLines: true,
    });

    const riverMap = new Map<string, { name: string; type: string; points: { seq: number; lat: number; lng: number }[] }>();
    const stations: MapPointNode[] = [];
    const ports: MapPointNode[] = [];

    parsed.data.forEach((row) => {
      const objType = row.loai_doi_tuong;
      const lat = parseFloat(row.vi_do);
      const lng = parseFloat(row.kinh_do);

      if (isNaN(lat) || isNaN(lng)) return;

      if (objType === 'mang_song') {
        // A GeoServer MultiLineString can contain disconnected parts whose
        // point sequence restarts at 1. Keep each part as an independent
        // Leaflet polyline; joining by feature id alone creates artificial
        // straight chords that appear offset from the basemap.
        const featureId = row.ma_doi_tuong || row.ten_doi_tuong;
        const geometryPart = row.phan_hinh_hoc || '1';
        const segId = `${featureId}:${geometryPart}`;
        const seq = parseInt(row.thu_tu_diem || '0', 10);
        if (!riverMap.has(segId)) {
          riverMap.set(segId, {
            name: row.ten_doi_tuong || 'Tuyến sông',
            type: row.lop_du_lieu || 'River',
            points: [],
          });
        }
        riverMap.get(segId)!.points.push({ seq, lat, lng });
      } else if (objType === 'tram_nghien_cuu') {
        stations.push({
          id: row.ma_tram || row.ten_doi_tuong,
          name: row.ten_doi_tuong,
          type: 'tram_nghien_cuu',
          lat,
          lng,
          stationCode: row.ma_tram,
        });
      } else if (objType === 'cang') {
        ports.push({
          id: row.ten_doi_tuong,
          name: row.ten_doi_tuong,
          type: 'cang',
          lat,
          lng,
        });
      }
    });

    const rivers: RiverSegment[] = [];
    riverMap.forEach((val, id) => {
      val.points.sort((a, b) => a.seq - b.seq);
      rivers.push({
        id,
        name: val.name,
        type: val.type,
        coordinates: val.points.map((p) => [p.lat, p.lng]),
      });
    });

    // Fallback station coordinates if CSV only contains polylines
    if (stations.length === 0) {
      stations.push(
        { id: '19803.0', name: 'Tân Châu', type: 'tram_nghien_cuu', lat: 10.800620, lng: 105.248016, stationCode: '19803.0' },
        { id: '39801.0', name: 'Châu Đốc', type: 'tram_nghien_cuu', lat: 10.705280, lng: 105.133507, stationCode: '39801.0' },
        { id: '980601.0', name: 'Vàm Nao', type: 'tram_nghien_cuu', lat: 10.578650, lng: 105.363373, stationCode: '980601.0' },
        { id: '19804.0', name: 'Mỹ Thuận', type: 'tram_nghien_cuu', lat: 10.275320, lng: 105.926323, stationCode: '19804.0' },
        { id: '39803.0', name: 'Cần Thơ', type: 'tram_nghien_cuu', lat: 10.052889, lng: 105.787139, stationCode: '39803.0' }
      );
    }

    if (ports.length === 0) {
      ports.push(
        { id: 'p1', name: 'Cảng Đồng Tháp', type: 'cang', lat: 10.7903, lng: 105.3456 },
        { id: 'p2', name: 'Cảng Long Xuyên', type: 'cang', lat: 10.3899, lng: 105.4391 },
        { id: 'p3', name: 'Cảng Cần Thơ', type: 'cang', lat: 10.0415, lng: 105.7875 },
        { id: 'p4', name: 'Cảng Vĩnh Long', type: 'cang', lat: 10.2589, lng: 105.9529 }
      );
    }

    cachedData = { rivers, stations, ports };
    return cachedData;
  } catch (error) {
    console.warn('Could not fetch CSV directly from public path, using fallback parsed data:', error);
    // Return embedded static data parsed from the CSV file for reliable offline rendering
    return getFallbackWaterwayData();
  }
}

function getFallbackWaterwayData(): ParsedWaterwayData {
  return {
    rivers: [
      {
        id: 'r_tien',
        name: 'Sông Tiền (Mekong Main Tributary)',
        type: 'River_Mekong',
        coordinates: [
          [10.80062, 105.248016],
          [10.75, 105.28],
          [10.65, 105.33],
          [10.57865, 105.363373],
          [10.45, 105.54],
          [10.35, 105.73],
          [10.27532, 105.926323],
        ],
      },
      {
        id: 'r_hau',
        name: 'Sông Hậu (Bassac River)',
        type: 'River_maintributary',
        coordinates: [
          [10.70528, 105.133507],
          [10.6, 105.25],
          [10.57865, 105.363373],
          [10.45, 105.41],
          [10.3899, 105.4391],
          [10.2, 105.6],
          [10.052889, 105.787139],
        ],
      },
      {
        id: 'r_vamnao',
        name: 'Kênh Vàm Nao (Nối Sông Tiền & Sông Hậu)',
        type: 'Connecting_Channel',
        coordinates: [
          [10.6, 105.25],
          [10.57865, 105.363373],
          [10.65, 105.33],
        ],
      },
    ],
    stations: [
      { id: '19803.0', name: 'Tân Châu', type: 'tram_nghien_cuu', lat: 10.800620, lng: 105.248016, stationCode: '19803.0' },
      { id: '39801.0', name: 'Châu Đốc', type: 'tram_nghien_cuu', lat: 10.705280, lng: 105.133507, stationCode: '39801.0' },
      { id: '980601.0', name: 'Vàm Nao', type: 'tram_nghien_cuu', lat: 10.578650, lng: 105.363373, stationCode: '980601.0' },
      { id: '19804.0', name: 'Mỹ Thuận', type: 'tram_nghien_cuu', lat: 10.275320, lng: 105.926323, stationCode: '19804.0' },
      { id: '39803.0', name: 'Cần Thơ', type: 'tram_nghien_cuu', lat: 10.052889, lng: 105.787139, stationCode: '39803.0' },
    ],
    ports: [
      { id: 'p1', name: 'Cảng Đồng Tháp', type: 'cang', lat: 10.7903, lng: 105.3456 },
      { id: 'p2', name: 'Cảng Long Xuyên', type: 'cang', lat: 10.3899, lng: 105.4391 },
      { id: 'p3', name: 'Cảng Cần Thơ', type: 'cang', lat: 10.0415, lng: 105.7875 },
      { id: 'p4', name: 'Cảng Vĩnh Long', type: 'cang', lat: 10.2589, lng: 105.9529 },
    ],
  };
}
