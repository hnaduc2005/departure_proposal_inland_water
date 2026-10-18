export interface DepartureOption {
  rank: number;
  departureTime: string;
  eta: string;
  duration: string;
  safetyMargin: string;
  bottleneckNode: string;
  status: 'Khuyến nghị' | 'Khả thi' | 'Rủi ro';
  isOptimal?: boolean;
}

export const DEMO_DECISION_RESULT = {
  optimalTime: '08:30',
  badge: 'Phương án phù hợp nhất (Optimal)',
  journeyDuration: '5 giờ 45 phút',
  expectedEta: '14:15',
  feasibleNodesCount: '18 / 18 nodes (100%)',
  bottleneckNode: 'Đoạn Vàm Nao (Mực nước min: +1.45m - Mớn nước dư: +0.35m)',
  safetyMargin: '+0.42m',
  dataStatus: 'Dữ liệu LSTM / GNN còn hiệu lực tin cậy',
  rationale: [
    'Điều kiện thủy văn đáp ứng mớn nước an toàn (≥ 2.2m) trên toàn tuyến đường thủy.',
    'Tận dụng đỉnh triều tại khu vực Vàm Nao vào khoảng 10:45, đảm bảo độ sâu luồng chạy.',
    'Không phát hiện node hạn chế mớn nước hoặc nguy cơ cạn tàu.',
    'Mô hình dự báo LSTM cho sai số thấp (< 0.02m) trong cửa sổ 12h tiếp theo.',
  ],
  topOptions: [
    {
      rank: 1,
      departureTime: '08:30',
      eta: '14:15',
      duration: '5h 45m',
      safetyMargin: '+0.42m',
      bottleneckNode: 'Vàm Nao',
      status: 'Khuyến nghị',
      isOptimal: true,
    },
    {
      rank: 2,
      departureTime: '09:00',
      eta: '14:45',
      duration: '5h 45m',
      safetyMargin: '+0.38m',
      bottleneckNode: 'Vàm Nao',
      status: 'Khả thi',
    },
    {
      rank: 3,
      departureTime: '08:00',
      eta: '13:45',
      duration: '5h 45m',
      safetyMargin: '+0.31m',
      bottleneckNode: 'Long Xuyên',
      status: 'Khả thi',
    },
    {
      rank: 4,
      departureTime: '09:30',
      eta: '15:15',
      duration: '5h 45m',
      safetyMargin: '+0.15m',
      bottleneckNode: 'Vàm Nao',
      status: 'Khả thi',
    },
    {
      rank: 5,
      departureTime: '06:30',
      eta: '12:15',
      duration: '5h 45m',
      safetyMargin: '-0.05m',
      bottleneckNode: 'Vàm Nao',
      status: 'Rủi ro',
    },
  ] as DepartureOption[],
};
