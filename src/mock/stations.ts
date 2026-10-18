export interface Station {
  id: string;
  code: string;
  name: string;
  lat: number;
  lng: number;
  river: string;
  currentLevel: number; // in meters
  previousLevel: number;
  trend: 'Rising' | 'Falling' | 'Stable';
  status: 'Normal' | 'Warning' | 'HighRisk';
  lastUpdated: string;
  warningLevel1: number;
  warningLevel2: number;
  warningLevel3: number;
}

export const STATIONS: Station[] = [
  {
    id: 'tc',
    code: '19803.0',
    name: 'Tân Châu',
    lat: 10.800620,
    lng: 105.248016,
    river: 'Sông Tiền (Mekong)',
    currentLevel: 2.85,
    previousLevel: 2.78,
    trend: 'Rising',
    status: 'Normal',
    lastUpdated: '12:00 24/08/2026',
    warningLevel1: 3.5,
    warningLevel2: 4.0,
    warningLevel3: 4.5,
  },
  {
    id: 'cd',
    code: '39801.0',
    name: 'Châu Đốc',
    lat: 10.705280,
    lng: 105.133507,
    river: 'Sông Hậu (Bassac)',
    currentLevel: 2.42,
    previousLevel: 2.45,
    trend: 'Falling',
    status: 'Normal',
    lastUpdated: '12:00 24/08/2026',
    warningLevel1: 3.0,
    warningLevel2: 3.5,
    warningLevel3: 4.0,
  },
  {
    id: 'vn',
    code: '980601.0',
    name: 'Vàm Nao',
    lat: 10.578650,
    lng: 105.363373,
    river: 'Sông Vàm Nao',
    currentLevel: 2.15,
    previousLevel: 2.05,
    trend: 'Rising',
    status: 'Normal',
    lastUpdated: '12:00 24/08/2026',
    warningLevel1: 2.8,
    warningLevel2: 3.2,
    warningLevel3: 3.8,
  },
  {
    id: 'mt',
    code: '19804.0',
    name: 'Mỹ Thuận',
    lat: 10.275320,
    lng: 105.926323,
    river: 'Sông Tiền',
    currentLevel: 1.68,
    previousLevel: 1.68,
    trend: 'Stable',
    status: 'Normal',
    lastUpdated: '12:00 24/08/2026',
    warningLevel1: 1.8,
    warningLevel2: 2.0,
    warningLevel3: 2.2,
  },
  {
    id: 'ct',
    code: '39803.0',
    name: 'Cần Thơ',
    lat: 10.052889,
    lng: 105.787139,
    river: 'Sông Hậu',
    currentLevel: 1.72,
    previousLevel: 1.62,
    trend: 'Rising',
    status: 'Normal',
    lastUpdated: '12:00 24/08/2026',
    warningLevel1: 1.9,
    warningLevel2: 2.0,
    warningLevel3: 2.1,
  },
];
