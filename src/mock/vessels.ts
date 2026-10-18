export interface Vessel {
  id: string;
  name: string;
  type: string;
  capacityTon: number;
  draftMeter: number; // Mớn nước an toàn
  speedKmH: number;
}

export const VESSELS: Vessel[] = [
  { id: 'v1', name: 'Tàu chở hàng khô TG-8899', type: 'Tàu chở hàng khô', capacityTon: 1500, draftMeter: 2.2, speedKmH: 14 },
  { id: 'v2', name: 'Xà lan đẩy ĐT-0512', type: 'Xà lan', capacityTon: 2000, draftMeter: 2.6, speedKmH: 12 },
  { id: 'v3', name: 'Tàu Container Sông Hậu 01', type: 'Tàu Container (300 TEU)', capacityTon: 3500, draftMeter: 3.1, speedKmH: 16 },
  { id: 'v4', name: 'Tàu xi măng Vĩnh Long 09', type: 'Tàu tự hành', capacityTon: 1000, draftMeter: 1.8, speedKmH: 15 },
];

export interface RouteOption {
  id: string;
  name: string;
  origin: string;
  destination: string;
  distanceKm: number;
  waypoints: string[];
}

export const ROUTES: RouteOption[] = [
  {
    id: 'r1',
    name: 'Hành lang Châu Đốc → Cần Thơ',
    origin: 'Châu Đốc',
    destination: 'Cần Thơ',
    distanceKm: 118,
    waypoints: ['Châu Đốc', 'Cần Thơ'],
  },
];
