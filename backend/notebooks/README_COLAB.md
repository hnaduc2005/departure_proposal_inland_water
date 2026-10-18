# Notebook train trên Google Colab

Ba notebook mới thực hiện pipeline hai tầng chỉ dùng mực nước tại 5 trạm và
thông số tuyến cấu hình/giả định:

1. `01_lstm_water_colab.ipynb`: upload một file `historical_water_level.csv`
   dạng long-format, làm sạch, resample 15 phút,
   tạo cửa sổ 72 giờ → 24 giờ, train LSTM và xuất
   `lstm_water_5station_v2.zip` cùng `lstm_data_bundle.npz`.
2. `02_route_gnn_colab.ipynb`: upload artifact LSTM, bundle dữ liệu và tùy chọn
   `route_config.json`, sinh graph theo chainage, train GNN biến thiên số nút
   và xuất `route_gnn_v2.zip`.
3. `03_pipeline_journey_report_colab.ipynb`: chạy LSTM → GNN cho 24 giờ, xếp
   hạng giờ khởi hành và xuất `journey_report.json` cùng profile CSV.

Trong Colab, chạy notebook 01 trước. Tải hai file đầu ra xuống rồi upload vào
notebook 02. Tải `route_gnn_v2.zip` xuống và upload cả ba file vào notebook 03.
Có thể dùng `route_config_template.json` làm mẫu, sau đó thay tọa độ, chainage,
độ sâu và bề rộng bằng cấu hình tuyến nghiên cứu.

CSV lịch sử cần có ba cột bắt buộc `timestamp`, `station_name`, `water_level`.
Các cột `source` và `crawl_time` được giữ ngoài pipeline, không làm feature cho
LSTM. Notebook tự ánh xạ `CanTho`, `ChauDoc`, `MyThuan`, `TanChau`, `VamNao`
về đúng thứ tự model.

LSTM giữ hợp đồng runtime hiện tại `[288, 5] → [96, 5]`. GNN mới dùng graph
route units với số nút `N` thay đổi theo `sampling_step_m`; các nút trung gian
được gắn cờ pseudo-target và không được xem là quan trắc thực địa. Khi báo cáo
NCKH, cần ghi rõ giới hạn này và bổ sung dữ liệu mặt cắt/quan trắc dọc tuyến nếu
cần đánh giá định lượng tại từng đoạn.

`route_gnn_v2.zip` là artifact của pipeline route variable-node mới. Runtime
GNN hiện tại trong ứng dụng vẫn là contract v1 cố định 5 nút/8 cạnh, vì vậy
chưa upload ZIP v2 vào màn hình **Mô hình AI** trước khi hoàn tất adapter
`route_gnn_v2` ở backend. Notebook 03 chạy độc lập bằng checkpoint v2 để kiểm
tra toàn bộ pipeline và tạo báo cáo.

Tên notebook theo quy trình nghiên cứu cũng có bản ổn định:
`01_lstm_preprocess_train.ipynb`, `02_route_graph_preprocess_train.ipynb` và
`03_pipeline_evaluate_export.ipynb` (các tên `*_colab.ipynb` vẫn được giữ để
không làm hỏng liên kết cũ).

Để chuẩn bị đầu vào Notebook 02 ngay từ repository, chạy:
`python backend/scripts/prepare_notebook02_inputs.py`.
Sau đó tải `backend/data/notebook02_inputs/notebook02_inputs.zip` lên Colab.
Bộ này chỉ dùng `historical_water_level.csv`, sinh route giả định 1 km gồm
119 route units và 236 cạnh có hướng, có checksum, quality report và nguồn
`assumed` cho các thông số chưa khảo sát.
