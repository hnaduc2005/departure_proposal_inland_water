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

Vào **Cài đặt → Cài đặt nâng cao → Nguồn API mực nước**. Adapter hỗ trợ GET/POST, JSON/CSV, đường dẫn lồng nhau bằng dấu chấm và quy đổi `m`, `cm`, `mm`.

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

Pipeline luôn lấy quan trắc đủ 5 trạm: Tân Châu, Châu Đốc, Vàm Nao, Mỹ Thuận, Cần Thơ. **Dự báo mực nước** và kết quả dự báo chung trên **Tổng quan** dùng model 5 trạm. **Phân tích hành trình**, **Đề xuất khởi hành** và **Mô phỏng hành trình** dùng riêng model 2 trạm Châu Đốc–Cần Thơ. Hai lựa chọn model được kích hoạt độc lập; đổi model dự báo chung không xóa phương án mô phỏng đang giữ. Mỗi lượt pipeline tạo riêng hai lượt dự báo, lưu đúng model và mốc thời gian. Lỗi hoặc thiếu quan trắc của luồng 5 trạm không ngăn luồng mô phỏng 2 trạm tạo kết quả.

API `/api/forecasts/latest` mặc định trả dự báo chung; `?scope=simulation` trả dự báo dành cho hành trình. `/api/simulation/config` và `/api/forecast/runs` chỉ chọn luồng mô phỏng. API Tổng quan có thêm `simulation_forecast_run` để đối chiếu đề xuất; `latest_forecast_run` vẫn là dự báo chung. LSTM 5 trạm cần đủ 288 mốc đồng bộ trong 72 giờ; thiếu dữ liệu thì báo không khả dụng, giữ cả 5 trạm trên giao diện. Không tạo số đo hoặc chuyển dữ liệu cũ thành quan trắc mới. Không có dự báo hợp lệ cho hành trình thì trả `INSUFFICIENT_DATA`.

Hành lang **Châu Đốc → Cần Thơ** (`r1`) hiện bật ghép tuyến tham chiếu HydroRIVERS với điểm đáy Hull 2018 đọc trực tiếp từ Shapefile. Tuyến tham chiếu dài khoảng 110,906 km, 24 nút/23 đoạn; không sửa chiều dài cấu hình cũ trong DB. Mô phỏng, phân tích và đề xuất dùng chung tuyến này. Mặt cắt dọc hiển thị điểm đáy, độ phủ và khoảng trống. Đã đối chiếu bốn mốc trạm và ghi phép đồng nhất 0 m; còn thiếu căn cứ mốc Vàm Nao nên chưa ghép mặt nước IDW 5 trạm với đáy để tính UKC. Xem [cấu hình và giới hạn dữ liệu](backend/data/README_simulation_survey.md).

Khi tắt ghép khảo sát bằng `simulation_survey.json: enabled=false`, chế độ giả định cũ vẫn có nhãn: blueprint 12 nút/11 đoạn, hạ cao độ đáy thêm 2,30 m một lần trong `assumed_route`, giữ cao độ đáy nhập riêng ở đầu/cuối. Khi đang chọn nguồn khảo sát, không dùng đáy giả định hoặc cao độ nhập theo blueprint cũ để lấp khoảng trống. Giới hạn tốc độ, bờ/bề rộng cảnh và công thức squat vẫn là giả định; hồ sơ tàu lấy từ DB. Đổi nguồn/cấu hình tạo phiên bản mới và cần phân tích lại phương án cũ.

Phương án đạt UKC nhưng có dự trữ dưới 0,15 m hoặc cần giảm tốc mang trạng thái `caution` (đạt có cảnh báo), vẫn đủ điều kiện xếp hạng. Phân tích và đề xuất giữ cảnh báo từ engine mô phỏng thay vì hiển thị mọi phương án đạt bằng cùng màu xanh.

### Nội suy giữa tuyến theo trọng số – độ trễ (hiệu chỉnh từ Delft3D)

Khi `backend/data/interpolation/lag_weight_config.json` có `enabled: true`, mực nước tại nút trung gian của tuyến r1 tính bằng

`η(x,t) = w_CĐ(x)·η_CĐ(t − τ_CĐ(x)) + w_CT(x)·η_CT(t − τ_CT(x))`, với `w_CĐ + w_CT = 1`,

đầu vào là chính dự báo LSTM 2 trạm, nên pipeline vẫn tự chạy, không cần dữ liệu ngoài hằng ngày. Tham số theo từng km nằm trong `route_interp_params_r1_delft_dec2025.json`, tạo bằng `python -m backend.scripts.calibrate_lag_weight_from_delft` từ 15 file Delft3D FM công khai (`marinemekong.com/data/delft_daily_nc/delft_20251208..22.nc`).

- Nhãn thời gian file Delft trễ khoảng 7 giờ so với quan trắc MRC (tương quan âm theo nhãn gốc, 0,94–0,99 sau khi dịch). Script mặc định `--time-shift-hours -7`; kiểm tra lại với file mới.
- Thử nghiệm trong mô hình (fit 7 ngày, kiểm tra 8 ngày): RMSE trung bình dọc tuyến 0,058 m, so với 0,159 m của trường triều biên độ/pha.
- Chưa có trạm đo trên tuyến để kiểm chứng (`real_world_interior_validation: false`). Tham số chỉ đại diện tháng 12, mực nước nền Châu Đốc 1,33–1,89 m. Khi mực nước nền Châu Đốc (trung bình ±12,5 giờ của dự báo) vượt `max_subtidal_chau_doc_m`, hoặc gần hai đầu khung dự báo không đủ dữ liệu, nút đó tự dùng lại trường triều cũ. Biên trên/dưới cộng thêm chênh lệch giữa hai phương pháp, như cách làm hiện có.
- Metadata dự báo trả `spatialMethod: LAG_WEIGHT_DELFT_CALIBRATED`, `spatialFallbackMethod` và `interiorCalibration`. Đặt `enabled: false` để quay về hành vi cũ.

### API và đồng bộ mô phỏng

- `GET /api/simulation/config`: tuyến giả định, phương tiện được cấu hình, lượt dự báo của model đang kích hoạt và lỗi nguồn dữ liệu hiện tại.
- `POST /api/simulation/run`: nhận `routeId`, `vesselId`, `departureTime`, `forecastRunId` và `configuration` (`simulationMode: "LIVE"`, `requiredUKC`, `speedStep`).
- `GET /api/simulation/water-level?node_id=...&timestamp=...&forecast_run_id=...`: đọc đúng lượt dự báo đã chọn; không ngoại suy ngoài phạm vi thời gian hoặc qua khoảng trống dữ liệu.
- `GET /api/forecast/runs`: metadata của lượt dự báo dùng chung, gồm model, phiên bản, thời gian hiệu lực và trạng thái dữ liệu.
- `POST /api/decisions/recommend`: có thể truyền `forecast_run_id` và `required_ukc_m`; dùng chính engine mô phỏng để kiểm tra toàn tuyến và tính lại ETA sau khi đổi tốc độ.

Trong mô phỏng, trạm đầu/cuối đọc dự báo 2 trạm trực tiếp; nút trung gian dùng trường nội suy triều của model này. Dự báo chung 5 trạm giữ kết quả tại cả 5 trạm và nội suy không gian riêng. Nội suy thời gian tuyến tính chỉ thực hiện giữa hai mốc 15 phút liền kề. Mực nước hiển thị là dự báo trung tâm; UKC dùng cận dưới thấp nhất hai đầu đoạn trong thời gian di chuyển, lấy cả các mốc dự báo ở giữa. Đây là quy tắc bảo thủ trên thông số giả định, không phải khảo sát luồng hoặc chứng nhận an toàn.

### Mô phỏng 3D V_DOPS

Mở **Mô phỏng hành trình** trên thanh điều hướng. Khu vực 3D tải riêng khi mở trang. Có thể xoay, kéo và thu phóng cảnh, theo tàu, hoặc chọn trạm để xem quan trắc và dự báo. Thanh thời gian phát hoặc tua trong khoảng khởi hành–ETA của lần chạy, theo giờ Việt Nam. Nếu WebGL gặp lỗi, bảng điều khiển và kết quả vẫn truy cập được.

Trang gửi `includePlaybackHydrology: true` khi gọi `POST /api/simulation/run`. Backend trả thêm chuỗi mực nước từng nút và từng trạm từ chính lượt dự báo đã dùng để đánh giá chuyến đi, kể cả lượt tái dựng lịch sử. Giao diện dùng chuỗi này cho cao độ mặt nước và biểu đồ tại thời điểm đang xem. Màu đoạn tuyến, tốc độ, UKC và ETA lấy từ kết quả đánh giá của backend.

Tọa độ trạm lấy từ API và vị trí tàu được nội suy theo lý trình. Ở chế độ **Toàn tuyến**, hình học lòng sông, bờ, kích thước công trình và gợn nước là minh họa. Khi thiếu dự báo, toàn cảnh dùng mặt nước minh họa và các ô số liệu hiển thị trạng thái thiếu. Chế độ **Đồ họa nhẹ** giảm mật độ cây, đổ bóng và chuyển động gợn nước.

**Mặt cắt dọc** là góc nhìn mặc định. Mặt nước dùng dự báo của lượt đang xem và tàu đặt theo lý trình, với L, B, T thể hiện cùng tỷ lệ. UKC tĩnh ở tâm là `mực nước − cao độ đáy − mớn nước`. Mặt cắt cũng kiểm tra điểm đáy cao nhất trong phạm vi thân tàu, dọc tim luồng với đáy giả định và theo cả chiều ngang với mặt cắt khảo sát. Phát tự động dừng tại điểm tiếp xúc đầu tiên tìm được trong mô phỏng. Có thể tua để xem các lát cắt sau điểm dừng. UKC dùng cho tối ưu khởi hành vẫn lấy từ backend và có tính squat.

Để nạp hồ sơ khảo sát, đặt `backend/data/longitudinal_profiles/r1.json` (hoặc thư mục tương ứng trong `NCKH_DATA_DIR`) rồi chạy lại mô phỏng. API hiện có trả hồ sơ khi `includeLongitudinalProfile` là `true`.

- Hồ sơ gồm `routeId`, `routeLengthKm`, `waterDatum` và `waterDatumSource`. Lý trình tính từ đầu tuyến mô phỏng. Ghi hệ cao độ đã xác minh cho giá trị dự báo trong `waterDatum`.
- `bed` tùy chọn có `datum`, `source` và `sections`. Mỗi mặt cắt có `chainageKm` và `points` gồm cặp `[offsetM, elevationM]`, từ bờ này sang bờ kia qua tim luồng tại offset 0. Hồ sơ phủ từ km 0 đến cuối tuyến.
- Mỗi mục trong `bridges` có `id`, `name`, `datum`, `source`, `chainageKm`, `deckLengthM` theo hướng luồng, `spanWidthM` trong khoang thông thuyền và `soffitElevationM` tại kết cấu thấp nhất trên khoang. `minimumAirGapM` là ngưỡng khai thác có thể cung cấp thêm.
- `vesselHeights` tra theo ID phương tiện. Mỗi mục có `airDraftM` ở điều kiện tải đang xét và `source`. Hệ thống dùng cao độ đáy kết cấu theo cùng hệ cao độ nước để tính hở đỉnh. Hồ sơ khác mốc sẽ được báo ở màn hình và loại khỏi phép tính tương ứng.

Với ghép điểm đáy đang bật, mặt cắt dọc dùng `sampledBed` do backend tạo từ nguồn và không dựng mặt cắt ngang. Hồ sơ cầu ngoài chỉ ghép nếu lý trình và mốc nước khớp; đáy đánh giá vẫn do bộ ghép tuyến dùng chung quyết định. Khi tắt ghép điểm và không có hồ sơ khảo sát, mới dùng đường đáy giả định cũ. Các đại lượng phụ thuộc dữ liệu thiếu giữ trạng thái chưa đủ dữ liệu.

Các phần chính:

- `backend/app/journey_context.py`: chọn snapshot dự báo, kiểm tra thời hạn, IDW và cấu hình tuyến/phương tiện dùng chung.
- `backend/app/journey_simulation_engine.py`: tốc độ, squat, UKC và timeline.
- `backend/app/journey_simulation_api.py`: API dùng dữ liệu model thật; dữ liệu mock cũ chỉ giữ cho kiểm thử đối chiếu.
- `backend/app/decisions.py`: đánh giá cùng engine cho từng giờ khởi hành.
- `src/services/journeyNavigation.ts`: mở phương án phân tích/đề xuất trong mô phỏng với đúng lượt dự báo, tàu, thời gian và UKC. Nếu cấu hình tàu/tuyến đã thay đổi, yêu cầu phân tích lại.

Mỗi chu kỳ pipeline thu nhận quan trắc, đối soát sai số và tạo dự báo bằng model đang kích hoạt. Quan trắc đầu vào quá cũ, thiếu trạm hoặc dự báo hết hạn không được đổi sang ngày hiện tại hay thay bằng số giả. Nhãn model trên giao diện lấy từ model đã tạo ra lượt dự báo, không lấy nhầm tên model mới kích hoạt.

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

Các artifact và scenario v1 cũ vẫn được giữ trong `backend/data/models` và thư mục archive để đối chiếu; module mô phỏng hành trình đọc snapshot dự báo vận hành và hồ sơ phương tiện; không ghi quan trắc giả vào dữ liệu vận hành.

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

Khi có dữ liệu nghiệp vụ, dùng `PUT /api/routes/{route_id}` để thay proxy bằng
`surveyed_bathymetry` hoặc `official_operational_notice`, đồng thời nhập số văn
bản/URL, hệ cao độ và ghi chú hiệu lực. Profile phương tiện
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


## Tái dựng hành trình lịch sử và nguồn thông số tàu

Chọn giờ khởi hành trong quá khứ ở Mô phỏng/Phân tích/Đề xuất sẽ tự dựng dự báo bằng model đang kích hoạt. Cửa sổ đầu vào kết thúc ở mốc 15 phút trước mốc khởi hành đã làm tròn xuống; không dùng quan trắc sau giờ khởi hành. Kết quả mang nhãn `HISTORICAL`, được lưu với trạng thái `historical_completed`/`historical_partial` và dùng chung khi mở phương án sang mô phỏng. Các lượt này không thay thế dự báo trực tiếp hay tham gia tính sai số vận hành. Đây là tái dựng bằng model hiện tại, không mặc định là kiểm định ngoài mẫu.

Thông số dài/rộng/mớn nước của v1–v4 lấy từ MRC 2023, Bảng 40, và JICA 2013, Bảng 3.3-33. Chi tiết và phạm vi áp dụng được công khai tại [danh mục nguồn tàu](backend/data/vessel_reference_sources.md), `backend/data/reference_inputs.json`, Cài đặt và các màn hình hành trình. Chỉ hồ sơ seed cũ còn nguyên được nâng cấp tự động; hồ sơ đã chỉnh sửa được giữ nguyên. Dữ liệu lịch sử đủ không đồng nghĩa luôn có giờ khởi hành đạt UKC: bảng vẫn trả các phương án và cho mở mô phỏng để xem vị trí không đạt ngưỡng.

## Hai bộ chạy và model LSTM hai trạm kết hợp nội suy

**Mô hình AI** giữ các model LSTM–GNN cũ và thêm engine `lstm2_tidal_route_v1`.
Chọn **Dùng mô hình này** để chuyển bộ chạy; thao tác chỉ thay cờ kích hoạt,
không xóa trọng số, bản ghi hay kết quả cũ. Sau khi chuyển, chọn **Chạy dự báo
với mô hình đã chọn**. Khi model thiếu dữ liệu, hệ thống báo lý do và không tự
bật một model khác. LSTM–GNN cũ vẫn cần đúng đầu vào và chính sách dữ liệu của nó.

Gói mới là `outputs/lstm2_tidal_route_v1.zip`, xây dựng từ nguyên gói đã train
`outputs/lstm_2stations_model.zip` và `preprocessed_2stations.zip`. Không train
lại trọng số. Runtime NumPy hỗ trợ đúng mạng LSTM64 → LSTM32 → Dense64 → Dense192,
được đối chiếu với 336 cửa sổ dự báo Keras đã xuất; chênh lệch lớn nhất khoảng
`1.073e-6 m`. Đầu vào 288 × 2, đầu ra 96 × 2, bước 15 phút.

```powershell
.\.venv\Scripts\python.exe -m backend.scripts.build_lstm2_route_model
.\.venv\Scripts\python.exe -m backend.scripts.register_lstm2_route_model
```

Lệnh đăng ký không kích hoạt và không ghi đè model cũ. Có thể kích hoạt bằng
giao diện; CLI cũng hỗ trợ `--activate`. Script lưu danh sách model và checksum
artifact trước khi đăng ký trong `outputs/lstm2_route_deployment_20261120`.

Nội suy dùng lý trình tuyến tham chiếu HydroRIVERS Châu Đốc → Cần Thơ.
Theo nguyên lý [TCARI](https://repository.library.noaa.gov/view/noaa/1689/noaa_1689_DS1.pdf),
nội suy riêng biên độ và pha của M2/S2/K1/O1, rồi cộng phần dư nội suy giữa hai
đầu: `H(s,t) = (1-x)[H_CD(t)-T_CD(t)] + x[H_CT(t)-T_CT(t)] + T(s,t)`.
Pha dùng nhánh chênh lệch ngắn nhất; hai trạm chưa xác định được trường pha bên
trong. Đây là thích nghi một chiều, chưa phải mô hình thủy động lực hay TCARI
hai chiều đầy đủ. Hệ số triều fit từ quan trắc tập train trong năm cuối trước
24/04/2024. Biên sai số hai đầu lấy phân vị 95% sai số tuyệt đối từ 403 cửa sổ
validation cách nhau ít nhất 24 giờ; tập này cũng đã dùng chọn epoch LSTM.
Biên giữa tuyến cộng độ nhạy giữa nội suy triều và nội suy tuyến tính; **không
phải khoảng tin cậy 95% đã kiểm chứng ở giữa tuyến**. Điểm tin cậy không gian
legacy được lưu bằng 0 để biểu thị chưa hiệu chỉnh; giao diện hiển thị trạng
thái chưa kiểm chứng thay cho phần trăm. Báo cáo test và baseline nằm trong
`outputs/lstm2_tidal_route_v1.validation.json`.

Mỗi lượt dự báo lưu cố định hệ số nội suy trong diagnostics, cùng 192 dự báo
hai trạm. Biểu đồ, hành trình và playback dùng cùng trường mực nước; không tải
lại hệ số của phiên bản mới cho một snapshot cũ. Tái dựng trước khi kết thúc
giai đoạn calibration bị chặn để tránh dùng hệ số/sai số từ tương lai.

Model mới chỉ yêu cầu chuyển mốc của Châu Đốc và Cần Thơ. Áp dụng offset 0 m
theo hồ sơ tham chiếu `backend/data/water_datum_evidence.json`; không sửa cờ
`vertical_datum_verified=false` của artifact huấn luyện gốc. Căn cứ hiện có là
tài liệu/metadata, chưa phải lịch sử kiểm định mốc trạm đầy đủ. Chuyển về model
năm trạm sẽ khôi phục yêu cầu đủ năm mốc, gồm Vàm Nao. Đáy khảo sát 2018 chỉ
dùng tính độ sâu ở nơi đủ hỗ trợ đo, không dùng làm nhãn mực nước hoặc lấp các
khoảng trống đáy. Sai số không gian cần quan trắc trung gian cùng thời kỳ để
kiểm chứng.

## Mô phỏng tàu trên mặt cắt đáy luồng

### Nối đề xuất với mô phỏng và nhập thông số tàu

Đối chiếu ngày 30/11/2026 đã chuyển model vận hành sang **LSTM 2 trạm + nội
suy triều** (`lstm2_tidal_route_v1`). Pipeline của engine này chỉ gọi provider
cố định Châu Đốc/Cần Thơ cùng các connector tổng hợp, đồng bộ với yêu cầu
readiness và inference; nguồn Vàm Nao cũ không làm pipeline hai trạm báo lỗi.
Khi chủ động đổi model trong giao diện, các snapshot đề xuất/mô phỏng giữ
trong phiên được làm mới để tránh tiếp tục xem kết quả model trước.

Trước khi ghép lại đáy, **điểm đáy gần tuyến** dùng vẽ và **điểm nông nhất
trong bán kính tra cứu** dùng đánh giá khác nhau. Ví dụ bộ khảo sát tại km 95,25:
hai cao độ lần lượt −8,269 m và −0,864 m; điểm nông cách mẫu tuyến khoảng
188,4 m. HydroRIVERS là mạng sông tham chiếu, không phải tim luồng khảo sát.
Kết quả không đạt của phép bao này chưa chứng minh mọi vệt chạy tàu trong sông
đều thiếu UKC. Không đổi ngưỡng hoặc chọn điểm sâu để ép phương án đạt.
Màn hình đề xuất hiển thị model, hiệu lực dự báo và nguyên nhân kèm các thành
phần mực nước/đáy/mớn nước/squat cho phương án bị loại.

Nguồn hiện hành dùng `bed_matching: VESSEL_CORRIDOR_TIN`: ghép mặt đáy tuyến
tính theo tam giác từ điểm đo gốc, kiểm tra dải rộng đúng `widthM` của tàu.
Bước dọc tối đa 50 m, chèn cả đỉnh gấp khúc của tuyến. Cao độ khống chế là
giá trị lớn nhất trên giao giữa từng tam giác và dải chạy, không chỉ tại vài
điểm lưới. Giữ cao độ nông hơn khi trùng XY. Mọi tam giác phải phủ hết ô dải,
có cạnh không vượt 400 m và mọi đỉnh hỗ trợ cách ô không quá 200 m. Khoảng
trống, vùng ngoài bao lồi và nguồn thẳng hàng không được coi là có đáy đo.
Đánh giá đoạn mở rộng hai đầu thêm nửa chiều dài tàu, dùng cùng các ô dải
với mặt cắt và kiểm tra tiếp xúc. Thay L/B làm đổi phiên bản cấu hình.

Tùy chọn nối khoảng trống vẫn tách riêng và có nhãn giả định; bỏ chọn thì
đoạn thiếu đáy trả `INSUFFICIENT_DATA`. Đây là ghép đáy trên tuyến HydroRIVERS
đang có, không tự dịch tuyến sang điểm sâu hoặc tự nhận là tim luồng khảo sát.

Màn hình **Đề xuất khởi hành** giữ nguyên khoảng tìm kiếm, thông số nhập và các
phương án khi chuyển sang mô phỏng hoặc màn hình khác trong cùng phiên mở ứng
dụng. Nút **Quay lại đề xuất** trong mô phỏng trở về bảng phương án đã tính.
Ngay dưới phần tổng hợp, bảng **Tất cả phương án và đề xuất** hiển thị mọi
mốc giờ, gồm đạt, không đạt và thiếu dữ liệu. Mỗi giờ đạt có thứ tự đề xuất;
`Ưu tiên #1` là lựa chọn đứng đầu. Mặc định sắp theo giờ tăng dần, có thể đổi
sang thứ tự đề xuất. Mỗi dòng có nút mô phỏng riêng; bộ đếm và bảng vẫn giữ
nguyên khi quay về từ mô phỏng. Nút **Đổi thông số** đưa đến biểu mẫu kịch bản.
Để thay bảng này bằng đánh giá của kịch bản mô phỏng mới, chạy lại mô phỏng rồi
chọn **Đề xuất cho kịch bản này**.

Cả hai màn hình có tùy chọn **Nhập thông số tàu cho hành trình**: chiều dài,
chiều rộng, mớn nước, tốc độ khai thác và chiều cao trên mặt nước tùy chọn.
Đây là đầu vào riêng của kịch bản, không cập nhật hồ sơ phương tiện trong DB.
API nhận `vesselParameters` tại `/api/simulation/run` và `vessel_parameters`
tại `/api/decisions/simulation` theo cùng hợp đồng `lengthM`, `widthM`,
`draftM`, `speedKmh`, `airDraftM`. Đề xuất chuyển đầy đủ các đầu vào này, lượt
dự báo, bước tốc độ, UKC và phiên bản cấu hình sang mô phỏng. Chiều cao chỉ
tham gia mô phỏng hở đỉnh khi có dữ liệu cầu phù hợp.

Mô phỏng hành trình mặc định mở **Thuyền trên mặt cắt**: cảnh cắt dọc 3D có
thân tàu, phần chìm theo mớn nước thật, mặt nước từ model đang chọn, biên dạng
đáy và đường điểm cạn lân cận. Bên dưới là mặt cắt toàn tuyến có biểu tượng tàu
di chuyển, đường `H − T`, vùng thiếu UKC và nút nhảy đến từng đoạn cạn. Cảnh
phối cảnh tuyến sông và màn hình điểm đo/TIN vẫn được giữ riêng.

Tùy chọn **Nội suy đáy ở đoạn thiếu** bật mặc định cho kịch bản hiển thị.
Giữ nguyên mọi mẫu đáy có hỗ trợ đo, nội suy tuyến tính theo lý trình qua các
mẫu thiếu, giữ cao độ điểm gần nhất ở đầu/cuối thiếu. Với bộ hiện tại, toàn bộ
445 mẫu có thể hiển thị: 276 mẫu có hỗ trợ, 164 mẫu nối khoảng trống, 5 mẫu giả
định ở biên. Sọc vàng và nhãn tại tàu phân biệt phần giả định. Không có bất kỳ
điểm hỗ trợ nào thì không sinh đáy thay thế. Bỏ chọn sẽ trả lại khoảng trống.

Mặt cắt 3D kéo ngang từ biên dạng dọc để thấy rõ đáy tàu, không tự nhận là mặt
cắt ngang đo đạc đầy đủ. Các điểm cạn lân cận trong vùng hỗ trợ được giữ lại
bằng đường nét đứt và dùng kiểm tra dọc thân. UKC tĩnh trong cảnh là
`H − T − z_cạn`, chưa trừ squat; kết quả backend về hành trình vẫn dùng đầu
vào gốc và cận dưới dự báo. Dữ liệu đo, mô hình dự báo và đánh giá gốc không
bị ghi đè bởi thao tác lấp khoảng trống. Thuyền vẫn hiển thị khi mắc cạn;
**Dừng khi thiếu UKC / chạm đáy / va cầu** bật mặc định ở mọi góc nhìn.
Tàu dừng tại đầu đoạn có UKC đánh giá dưới yêu cầu, hoặc tại thời điểm chạm
đáy/va cầu nếu nguy cơ đó xuất hiện sớm hơn. Điểm dừng chặn cả phát nhanh
và tua qua nguy cơ; đổi góc nhìn không bỏ qua giới hạn. Thông báo phân biệt
dừng do UKC đánh giá của cả đoạn với chạm đáy tại tàu. Bỏ chọn tùy chọn này
để xem tiếp kịch bản, không thay đổi kết quả đánh giá.

Mặt cắt phân biệt **UKC tĩnh tại tàu** với **UKC đánh giá đoạn**. Kết quả
đánh giá đoạn lấy trực tiếp từ backend, dùng cận dưới mực nước trong thời
gian qua đoạn, đáy cao nhất dưới vệt chạy trên cả đoạn và trừ squat. Đoạn
bị hạn chế được khoanh đỏ trên mặt cắt toàn tuyến và liệt kê kèm UKC/yêu
cầu; không suy ra trạng thái hành trình từ biên dạng tĩnh. Màu nút từ 02
đến Đích biểu thị kết quả đoạn vừa đi qua. Bảng cạnh mặt cắt hiển thị riêng
mực nước, đáy, mớn nước, squat và UKC đánh giá của đoạn đang xem.
