export interface ForecastComparisonPoint {
  time: string;
  observed: number;
  forecast: number;
  error: number;
}

export const LSTM_FORECAST_DATA: Record<string, ForecastComparisonPoint[]> = {
  tc: [
    { time: '12:00', observed: 2.85, forecast: 2.84, error: -0.01 },
    { time: '13:00', observed: 2.88, forecast: 2.89, error: 0.01 },
    { time: '14:00', observed: 2.92, forecast: 2.91, error: -0.01 },
    { time: '15:00', observed: 2.95, forecast: 2.96, error: 0.01 },
    { time: '16:00', observed: 2.98, forecast: 2.97, error: -0.01 },
    { time: '17:00', observed: 2.92, forecast: 2.94, error: 0.02 },
    { time: '18:00', observed: 2.88, forecast: 2.87, error: -0.01 },
    { time: '19:00', observed: 2.80, forecast: 2.81, error: 0.01 },
    { time: '20:00', observed: 2.72, forecast: 2.70, error: -0.02 },
    { time: '21:00', observed: 2.61, forecast: 2.62, error: 0.01 },
    { time: '22:00', observed: 2.50, forecast: 2.51, error: 0.01 },
    { time: '23:00', observed: 2.40, forecast: 2.39, error: -0.01 },
  ],
  vn: [
    { time: '12:00', observed: 2.15, forecast: 2.16, error: 0.01 },
    { time: '13:00', observed: 2.20, forecast: 2.21, error: 0.01 },
    { time: '14:00', observed: 2.25, forecast: 2.24, error: -0.01 },
    { time: '15:00', observed: 2.30, forecast: 2.29, error: -0.01 },
    { time: '16:00', observed: 2.32, forecast: 2.33, error: 0.01 },
    { time: '17:00', observed: 2.28, forecast: 2.27, error: -0.01 },
    { time: '18:00', observed: 2.22, forecast: 2.21, error: -0.01 },
    { time: '19:00', observed: 2.14, forecast: 2.15, error: 0.01 },
    { time: '20:00', observed: 2.05, forecast: 2.06, error: 0.01 },
    { time: '21:00', observed: 1.95, forecast: 1.94, error: -0.01 },
    { time: '22:00', observed: 1.85, forecast: 1.86, error: 0.01 },
    { time: '23:00', observed: 1.76, forecast: 1.75, error: -0.01 },
  ],
};

export interface GnnSpatialNode {
  id: string;
  name: string;
  lat: number;
  lng: number;
  river: string;
  isStation: boolean;
  estimatedWaterLevel: number;
  confidence: number;
  status: 'Normal' | 'Warning';
}

export const GNN_SPATIAL_NODES: GnnSpatialNode[] = [
  { id: 'n1', name: 'Tân Châu (Trạm)', lat: 10.800620, lng: 105.248016, river: 'Sông Tiền', isStation: true, estimatedWaterLevel: 2.85, confidence: 0.98, status: 'Normal' },
  { id: 'n2', name: 'Châu Đốc (Trạm)', lat: 10.705280, lng: 105.133507, river: 'Sông Hậu', isStation: true, estimatedWaterLevel: 2.42, confidence: 0.97, status: 'Normal' },
  { id: 'n3', name: 'Kênh Xáng Tân Châu', lat: 10.751200, lng: 105.201000, river: 'Kênh Xáng', isStation: false, estimatedWaterLevel: 2.64, confidence: 0.94, status: 'Normal' },
  { id: 'n4', name: 'Vàm Nao (Trạm)', lat: 10.578650, lng: 105.363373, river: 'Sông Vàm Nao', isStation: true, estimatedWaterLevel: 2.15, confidence: 0.99, status: 'Normal' },
  { id: 'n5', name: 'Cảng Long Xuyên', lat: 10.389900, lng: 105.439100, river: 'Sông Hậu', isStation: false, estimatedWaterLevel: 1.95, confidence: 0.92, status: 'Normal' },
  { id: 'n6', name: 'Chợ Mới (Khu vực nông)', lat: 10.465000, lng: 105.512000, river: 'Sông Tiền', isStation: false, estimatedWaterLevel: 1.78, confidence: 0.89, status: 'Warning' },
  { id: 'n7', name: 'Mỹ Thuận (Trạm)', lat: 10.275320, lng: 105.926323, river: 'Sông Tiền', isStation: true, estimatedWaterLevel: 1.68, confidence: 0.98, status: 'Normal' },
  { id: 'n8', name: 'Cần Thơ (Trạm)', lat: 10.052889, lng: 105.787139, river: 'Sông Hậu', isStation: true, estimatedWaterLevel: 1.72, confidence: 0.97, status: 'Normal' },
];
