# departure_proposal_inland_water

Hệ thống hỗ trợ vận tải thủy ĐBSCL.

Ứng dụng gồm frontend React/Leaflet và backend FastAPI/PostgreSQL trên Neon. Backend lưu dữ liệu quan trắc thật, chạy pipeline định kỳ, dự báo mực nước, đối soát sai số và đánh giá thời điểm khởi hành theo phương tiện/tuyến. SQLite chỉ còn là fallback cho phát triển cục bộ và kiểm thử.

## Khởi động

Yêu cầu Python 3.11+ và Node.js 20+.

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r backend\requirements.txt
npm install
```

Tạo `backend/.env` từ mẫu rồi thay hai connection string bằng giá trị trong Neon Console:

```powershell
Copy-Item backend\.env.example backend\.env
```

- `DATABASE_URL`: endpoint có `-pooler`, dùng cho lưu lượng ứng dụng.
- `DIRECT_DATABASE_URL`: endpoint trực tiếp, dùng riêng cho migration.
- Cả hai URL nên giữ `sslmode=require&channel_binding=require`.

Khởi tạo hoặc nâng cấp schema qua kết nối trực tiếp:

```powershell
.\.venv\Scripts\python.exe -m alembic -c backend\alembic.ini upgrade head
```

Mở hai terminal tại thư mục dự án:

```powershell
npm run dev:backend
```

```powershell
npm run dev
```

- Giao diện: `http://localhost:5173`
- API: `http://127.0.0.1:8000/api`
- Swagger: `http://127.0.0.1:8000/docs`

Lần chạy đầu sau migration, backend nạp 5 trạm, phương tiện/tuyến tham chiếu và 33.395 nút mạng sông vào Neon. Bộ lập lịch mặc định chạy đúng các mốc 15 phút; DB lease bảo đảm nhiều worker không chạy trùng một pipeline.

## Cấu hình nguồn mực nước

Vào **Cấu hình → Nguồn API mực nước**. Adapter hỗ trợ GET/POST, JSON/CSV, đường dẫn lồng nhau bằng dấu chấm và quy đổi `m`, `cm`, `mm`.

Ví dụ response:

```json
{
  "data": {
    "observations": [
      {"station": "TC01", "time": "2026-08-24T12:00:00+07:00", "level_cm": 245}
    ]
  }
}
```

Cấu hình tương ứng:

- Records path: `data.observations`
- Trường mã trạm: `station`
- Trường thời gian: `time`
- Trường mực nước: `level_cm`
- Đơn vị: `cm`
- Ánh xạ trạm: `{"TC01":"tc"}`

Không lưu API token vào CSDL. Nhập tên header và **tên biến môi trường** (ví dụ `MRC_API_TOKEN`), rồi đặt giá trị biến môi trường trước khi chạy backend:

```powershell
$env:MRC_API_TOKEN='Bearer ...'
npm run dev:backend
```

Nút **Kiểm thử kết nối** chỉ đọc và chuẩn hóa mẫu; pipeline mới ghi dữ liệu. Pipeline kiểm tra mã trạm, timestamp, trùng lặp và khoảng mực nước hợp lý trước khi lưu.

### Nguồn MRC Highcharts

Backend có sẵn cấu hình cho Tân Châu, Vàm Nao, Châu Đốc, Mỹ Thuận và Cần Thơ. Mỗi endpoint được gắn với một `fixed_station_id`, đọc điểm Highcharts tại `series.0.data` theo dạng `[epoch_milliseconds, water_level_m]`. Chart key chỉ đặt trong biến môi trường:

```powershell
$env:MRC_DATA_PORTAL_CHART_KEY='...'
```

Lần chạy đầu backfill khoảng sáu tháng. Các lần sau truyền `sd`/`ed` với overlap 24 giờ, lọc theo timestamp mới nhất và dùng unique constraint để chống ghi trùng. Timestamp nguồn được giữ nguyên; pipeline không ép các điểm 5/10 phút về mốc 15 phút.

## Pipeline và quyết định

## Chế độ dữ liệu lõi và GNN–LSTM

Luồng vận hành mặc định dùng dữ liệu quan trắc mực nước, tọa độ trạm và tọa độ mạng sông. Các bundle mưa, thủy triều, khí tượng và địa hình bổ sung cũ được giữ trong kho để đối chiếu nhưng không được đọc bởi pipeline (`NCKH_CORE_DATA_ONLY=true`).

Màn hình **Mô phỏng hành trình** là một module frontend độc lập dùng backend mock. Module dựng hành lang Sông Hậu bằng 15 node, 14 segment, ba phương tiện giả lập, mô hình sông 3D, tàu di chuyển theo timeline và biểu đồ mực nước dọc tuyến. Mọi số liệu trong module đều gắn nhãn `MOCK`; không đọc dữ liệu quan trắc, AI, nội suy, AIS hoặc GPS thật.

Luồng đề xuất khởi hành chỉ sử dụng hành lang cố định **Châu Đốc → Cần Thơ** (`r1`) và đánh giá tại đúng hai trạm đầu/cuối. Các tuyến seed cũ được chuyển sang trạng thái không hoạt động khi backend khởi động.

### API và cấu trúc module mô phỏng

Frontend chỉ phụ thuộc hợp đồng `SimulationResult`, nên có thể thay bộ sinh mock bằng Forecast API và Spatial Interpolation API mà không sửa component giao diện.

- `GET /api/simulation/config`: danh sách route, phương tiện và cấu hình mặc định.
- `POST /api/simulation/run`: sinh timeline, ETA, mực nước, UKC và condition cho một kịch bản.
- `GET /api/simulation/water-level`: abstraction mực nước mock theo node/thời điểm.
- `GET /api/routes/{route_id}/nodes`: danh sách node của tuyến mô phỏng.
- `GET /api/routes/{route_id}/segments`: danh sách segment; thời gian được tính theo phương tiện.

Các phần chính:

- `backend/app/mock_journey_data.py`: dữ liệu và business logic mock.
- `backend/app/journey_simulation_api.py`: REST API mock.
- `src/types/simulation.ts`: hợp đồng TypeScript.
- `src/services/simulationApi.ts`: lớp gọi API và abstraction mực nước.
- `src/hooks/useSimulationPlayback.ts`: play/pause/reset/seek/speed.
- `src/components/simulation/`: cảnh 3D, timeline, panel chi tiết và route profile.
- `src/views/JourneySimulationView.tsx`: composition cấp màn hình, không chứa mock data.

Mỗi chu kỳ:

1. Đọc tất cả provider đang bật.
2. Chuẩn hóa UTC/đơn vị và ghi sự kiện chất lượng dữ liệu.
3. Đối soát các dự báo đã đến hạn để tính MAE, RMSE, R² 30 ngày.
4. Tạo dự báo trạm và ước lượng không gian cho waypoint không có trạm.
5. Lưu toàn bộ phiên chạy để theo dõi/audit.

Mô hình vận hành mặc định là baseline mùa vụ–xu hướng và IDW, để hệ thống chạy được ngay nhưng không giả danh kết quả LSTM/GNN. Gói mô hình ZIP có `manifest.json` có thể đăng ký trong Model Registry; chỉ engine có runtime adapter mới được kích hoạt.

### Runtime LSTM 5 trạm

Backend hỗ trợ trực tiếp `lstm_5stations_artifacts.zip`, kể cả khi gói không có `manifest.json`. Khi import, backend kiểm tra đường dẫn ZIP, tổng kích thước giải nén, Keras `Functional` hoặc `Sequential` theo đúng chuỗi 5 lớp được hỗ trợ, kiểu và kích thước từng tensor trọng số, thứ tự trạm, scaler và SHA-256 thực tế của artifact. Model được chạy bằng adapter NumPy/HDF5 với đúng phép tính LSTM Keras ở chế độ inference, không cần cài toàn bộ TensorFlow.

Hợp đồng dữ liệu của model:

- thứ tự trạm: `TAN_CHAU`, `CHAU_DOC`, `VAM_NAO`, `MY_THUAN`, `CAN_THO`;
- đầu vào: 288 bước × 5 trạm, tương ứng 72 giờ ở bước 15 phút;
- đầu ra: 96 bước × 5 trạm, tương ứng 24 giờ;
- chuẩn hóa riêng từng trạm theo `scaler.json` trong artifact;
- chỉ nhận cửa sổ đồng bộ, đủ dữ liệu cả 5 trạm; không nội suy thêm qua khoảng trống, đúng chính sách dataset huấn luyện.

Khoảng dự báo trên giao diện dùng RMSE kiểm thử theo các mốc 1/6/12/24 giờ trong artifact. Đây là khoảng bất định thực nghiệm, còn MAE/RMSE/R² vận hành tiếp tục được pipeline cập nhật từ dự báo đã đến hạn và quan trắc thật.

### Huấn luyện và export GNN–LSTM

> Quy trình hiện hành là `01_lstm_preprocess_train.ipynb` → `02_route_graph_preprocess_train.ipynb` → `03_pipeline_evaluate_export.ipynb`. Notebook 02 chỉ dùng dự báo LSTM 5 trạm, tọa độ tuyến và các thông số tuyến được cấu hình; không dùng mưa, triều, khí tượng hay dữ liệu ngoại lai. Artifact `route_gnn_v2.zip` dùng trọng số NPZ, graph tuyến, scaler, metrics và checksum; backend chạy bằng runtime NumPy, còn quyết định hành trình dùng cận dưới 95% của mực nước dự báo.

Notebook Colab mới [`backend/notebooks/02_route_graph_preprocess_train.ipynb`](backend/notebooks/02_route_graph_preprocess_train.ipynb) nhận artifact LSTM và route configuration, sinh graph theo route units rồi train GNN biến thiên số nút. Notebook độc lập với project root; các input route giả định có thể tạo bằng `python backend/scripts/prepare_notebook02_inputs.py`.

Dataset v1.1 bổ sung bảy biến khí tượng causal ngoài mực nước từ NASA POWER (nhiệt độ, độ ẩm, áp suất, tốc độ/hướng gió và biến thiên áp suất) cùng bảy valid-mask. Tập train dùng stride 6 giờ, tăng từ 1.359 lên 5.458 cửa sổ mà không sinh quan trắc giả; validation/test giữ nguyên 451/451 cửa sổ và ranh giới thời gian. Cấu hình model v1.2 giảm số tham số, tăng dropout/weight decay, thêm mask-aware input noise, covariate dropout và random node-history dropout chỉ ở train.

Lựa chọn forcing dựa trên hướng tiếp cận GNN–LSTM đa biến trong [FloodGTN](https://arxiv.org/abs/2310.07631), nơi rainfall, tide và các covariate tương lai/có sẵn được đưa vào graph forecasting. Dữ liệu khí tượng dùng [NASA POWER Hourly API](https://power.larc.nasa.gov/docs/services/api/temporal/hourly/) và chính sách causal một giờ; POWER mô tả trường khí tượng từ MERRA-2/GEOS ở [meteorology methodology](https://power.larc.nasa.gov/docs/methodology/meteorology/). Nguồn thủy văn đối chiếu và bối cảnh trạm vẫn là [MRC Data and Information Services](https://www.mrcmekong.org/data-and-information-systems-and-services/).

Trên Colab phải bật `Runtime → Change runtime type → T4 GPU` trước khi chạy. Notebook yêu cầu CUDA, in tên/dung lượng GPU và hiển thị progress bar theo epoch, batch train và batch validation; nó không còn âm thầm fallback sang CPU.

Tạo ZIP dataset để upload bằng:

```powershell
Copy-Item backend\data\processed_gnn_v1_1.zip processed_gnn.zip
```

Các artifact và scenario v1 cũ vẫn được giữ trong `backend/data/models` và thư mục archive để đối chiếu; module mô phỏng hành trình mới không đọc hoặc ghi vào các bảng quan trắc/dự báo vận hành.

ZIP chứa trọng số float32 dạng NPZ không dùng pickle, graph, scaler train-only, metrics test/LOSO và SHA-256 của mọi member. Backend kiểm tra lại toàn bộ hợp đồng 288 bước vào, 96 bước ra, 5 node, 8 cạnh và schema 35 hoặc 49 dynamic feature (21 static, 9 edge) trước khi đăng ký. API nhận alias `kind=GNN_LSTM` và lưu canonical kind `SPATIOTEMPORAL` trong Model Registry.

Artifact GNN–LSTM được **kiểm định, đăng ký và có thể kích hoạt realtime** bằng runtime NumPy `torch_gnn_lstm_v1`. Runtime dựng đúng schema 35/49 dynamic feature theo artifact, đọc graph/static/scaler từ ZIP và dùng mask 0 cùng giá trị neutral đã huấn luyện khi nguồn mưa/triều/khí tượng thực sự thiếu; không nội suy hoặc tạo dữ liệu giả. Khi kích hoạt GNN–LSTM, model TEMPORAL đang chạy được tắt atomically; LSTM cũ và IDW vẫn được giữ làm baseline/fallback trong registry.

Bộ đánh giá hành trình chỉ xếp hạng phương án khi mọi waypoint có dự báo và có một trong hai cấu hình:

- cao độ đáy luồng để tính độ sâu khả dụng; hoặc
- ngưỡng mực nước tối thiểu.

Nếu thiếu, API trả `insufficient_data` và giao diện hiển thị **Chưa đủ cơ sở đánh giá**, không kết luận an toàn.

### Cấu hình đầu vào có truy xuất nguồn

Danh mục máy đọc được nằm tại
[`backend/data/reference_inputs.json`](backend/data/reference_inputs.json). Các giá trị seed
được chia rõ theo mức độ sử dụng:

- mã, tọa độ, chuỗi 15 phút của 5 trạm lấy từ MRC Data Portal/API;
- cấp báo động lũ lấy đúng Phụ lục I Quyết định 05/2020/QĐ-TTg. Đây là ngưỡng
  phòng chống lũ, **không** phải ngưỡng chạy tàu;
- bốn profile sà lan 1.000–3.000 DWT lấy mớn nước/TEU từ Bảng 2.4 của World
  Bank (2024), tốc độ tham chiếu 12–15 km/h từ đánh giá đội tàu ĐBSCL;
- mọi waypoint có ngưỡng thấp `research_proxy`, là phân vị 5% của chuỗi MRC đã
  QC giai đoạn 2018-04-25–2026-08-09. Điểm ngoài trạm dùng IDW `1/d²`, cùng
  công thức với baseline không gian của backend.

`research_proxy` chỉ giúp hoàn tất luồng sàng lọc của đề tài. API đưa basis và
nguồn vào từng `JourneyCheck`, readiness trả `advisory_only=true`, và giao diện
luôn cảnh báo rằng kết quả không thay thế bình đồ độ sâu, thông báo luồng còn
hiệu lực, hồ sơ đăng kiểm hoặc quyết định của người điều khiển. Copernicus DEM
và JRC Surface Water tuyệt đối không được dùng làm cao độ đáy luồng.

Khi có dữ liệu nghiệp vụ, vào **Cấu hình → Ngưỡng khai thác theo tuyến** để
thay proxy bằng `surveyed_bathymetry` hoặc `official_operational_notice`, đồng
thời nhập số văn bản/URL, hệ cao độ và ghi chú hiệu lực. Profile phương tiện
tham chiếu cũng phải được thay bằng mớn nước, kích thước và UKC trong hồ sơ tàu
thực tế.

Nguồn chính: [MRC Data API](https://data-services.mrcmekong.org/), [MRC Water
Level Portal](https://portal.mrcmekong.org/time-series/water-level), [Quyết
định 05/2020/QĐ-TTg](https://congbao.chinhphu.vn/van-ban/quyet-dinh-so-05-2020-qd-ttg-30609/29770.htm),
[01/VBHN-BGTVT năm 2022](https://datafiles.chinhphu.vn/cpp/files/vbpq/2022/01/01gtvt.pdf)
và [World Bank 2024](https://documents1.worldbank.org/curated/en/099111924101028412/pdf/P179285-55ca4541-af7d-4aa7-8462-30e86b67cff9.pdf).

## Biến môi trường

Xem [backend/.env.example](backend/.env.example). Ứng dụng ưu tiên biến môi trường do nền tảng triển khai cung cấp và tự nạp `backend/.env` hoặc `.env` khi chạy cục bộ. Không commit hai file chứa secret này.

## Kiểm thử

```powershell
python -m pytest backend\tests -q -p no:cacheprovider
npm run build
```

## Vận hành realtime và readiness

Khi model `torch_gnn_lstm_v1` đang hoạt động, pipeline duy trì một **runtime
overlay** cho dữ liệu bổ sung. NASA POWER (mưa và khí tượng MERRA-2/GEOS-IT giờ, IMERG ngày)
cùng IOC Vũng Tàu được kiểm tra mỗi 6 giờ với lookback 10 ngày. Overlay được
ghi atomically trong `backend/data/runtime_supplemental/`; bundle huấn luyện
trong `gnn_supplemental/processed` luôn bất biến. Nếu nguồn ngoài tạm lỗi,
runtime giữ bản hợp lệ gần nhất và dùng missing-mask/giá trị neutral đã huấn
luyện, không nội suy xuyên gap và không tạo dữ liệu giả.

Mỗi `forecast_run` lưu `diagnostics` gồm coverage mực nước, thời điểm hợp lệ
mới nhất của mưa/triều/khí tượng, tỷ lệ hợp lệ của từng feature, station cutoff và phương
pháp không gian. Các endpoint vận hành:

- `GET /api/health`: kiểm tra tiến trình API và kết nối CSDL.
- `GET /api/readiness`: kiểm tra end-to-end PostgreSQL, scheduler, pipeline,
  5 provider MRC cùng secret, độ mới quan trắc, cấu hình phương tiện/tuyến,
  artifact/runtime đang kích hoạt và trạng thái refresh mưa/triều; trả HTTP 503
  nếu hệ thống không sẵn sàng. Trường `input_configuration.advisory_only` phân
  biệt cấu hình nghiên cứu với ràng buộc luồng đã được khảo sát/công bố.
- `POST /api/pipeline/run`: chạy ngay một chu kỳ ingest → evaluate → forecast.

Các biến môi trường tương ứng đã có trong `backend/.env.example`:

- `NCKH_SUPPLEMENTAL_REFRESH_ENABLED=true`
- `NCKH_SUPPLEMENTAL_REFRESH_INTERVAL_HOURS=6`
- `NCKH_SUPPLEMENTAL_LOOKBACK_DAYS=10`
- `NCKH_SUPPLEMENTAL_TIMEOUT_SECONDS=90`
- `NCKH_STATION_STALE_AFTER_MINUTES=360`
- `NCKH_PIPELINE_STALE_AFTER_MINUTES=45`

Thiết kế bám theo tài liệu chính thức: [Neon connection
pooling](https://neon.com/docs/connect/connection-pooling), [FastAPI
lifespan](https://fastapi.tiangolo.com/advanced/events/), [NASA POWER Hourly
API](https://power.larc.nasa.gov/docs/services/api/temporal/hourly/), [MRC Data
API](https://data-services.mrcmekong.org/) và [MRC Data
Portal](https://portal.mrcmekong.org/time-series).
