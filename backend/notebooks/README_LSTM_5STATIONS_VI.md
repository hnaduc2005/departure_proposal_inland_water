# LSTM dự báo mực nước năm trạm

Hai notebook nhận CSV tải lên trên Google Colab và được lưu ở trạng thái chưa chạy.
Kiến trúc giữ hai lớp LSTM 64 và 32 của mô hình hai trạm đang dùng, với năm biến
mực nước đầu vào và năm chuỗi dự báo đầu ra.

## Bước 1 Xử lý dữ liệu

Mở `01_preprocess_5stations_csv.ipynb` trong Colab và chạy các ô từ đầu. Khi xuất
hiện nút chọn tệp, upload đồng thời năm CSV từng trạm hoặc hai CSV gộp sau khi
giải nén hai bộ dữ liệu đã tải.

- `water_levels_2stations_20180425_20261120.csv` có Châu Đốc và Cần Thơ.
- `water_levels_3stations_20100816_20261121.csv` có Mỹ Thuận, Tân Châu và Vàm Nao.

Các cột đầu vào gồm `station_code` hoặc `station_name`, `water_level` và
`timestamp` hoặc `timestamp_epoch_ms`. Notebook nhận tên có dấu, tên TanChau,
ChauDoc, VamNao, MyThuan, CanTho và mã chuẩn tương ứng.

Thứ tự cố định là TAN_CHAU, CHAU_DOC, VAM_NAO, MY_THUAN, CAN_THO. Dữ liệu MRC
đã tải dùng mét và timestamp UTC có offset. Đổi cấu hình múi giờ nếu nguồn CSV
khác thực sự ghi giờ Việt Nam không có offset.

Mặc định lấy khoảng giao thời gian của năm trạm. Với dữ liệu vừa tải, khoảng
này kết thúc 04/09/2026 UTC do thời hạn của Vàm Nao. Dữ liệu Tân Châu trước năm
2018 nằm trong hồ sơ nguồn và được thống kê ngoài khoảng mô hình.

Train dùng thời kỳ trước 01/01/2024 UTC, validation trong năm 2024, test từ
01/01/2025 UTC. Sửa hai mốc trong CONFIG để thống nhất với thực nghiệm GNN khi
so sánh. Tùy chọn SPLIT_MODE='ratios' dùng tỷ lệ 70/15/15 trên khoảng giao.

Scaler học từ quan trắc train. Mỗi cửa sổ cần đủ năm trạm trong 72 giờ đầu vào
và 24 giờ mục tiêu, nằm trọn trong một tập thời gian. Khoảng thiếu được biểu
diễn bằng NaN và mask. Mốc ngoài lưới, bản ghi lỗi, mâu thuẫn và ngoài QC có
hồ sơ kiểm tra. Khoảng QC từ −5 đến 6 m có thể điều chỉnh theo hồ sơ từng trạm.

Tải `preprocessed_5stations.zip` sau khi notebook xuất xong. Gói có NPZ,
timeline, audit, cấu hình, scaler, manifest SHA256 và CSV nguồn theo tùy chọn.

## Bước 2 Huấn luyện

Mở `02_train_lstm_5stations.ipynb`. Bật Runtime → Change runtime type → T4 GPU.
Đặt `RUN_TRAINING=True` trong ô cấu hình rồi chạy các ô từ đầu và upload
`preprocessed_5stations.zip` từ bước 1.

Đầu vào mặc định là 288 × 5, đầu ra 96 × 5, bước 15 phút. Mạng gồm LSTM64,
dropout 0.1, LSTM32, Dense64 ReLU, dropout 0.1, Dense480 và Reshape96×5.
Adam dùng learning rate 0.001, batch 128, tối đa 100 epochs. Checkpoint chọn
theo validation, có early stopping và giảm learning rate.

Notebook đánh giá MAE, RMSE và R² cho từng trạm và các hạn 1, 3, 6, 12, 24 giờ,
so với Persistence và Seasonal24h trên cùng mẫu test. Gói xuất sau huấn luyện
là `lstm_5stations_stacked_model.zip`, gồm model Keras, cấu trúc mạng, scaler,
thứ tự trạm, dự báo test, metrics, lịch sử loss và manifest.

## Ghép với hệ thống mô phỏng

Gói model dùng schema `lstm5_stacked_model_v1` cho kiến trúc 64/32. Tích hợp vào
ứng dụng cần bộ đọc phù hợp với schema và cấu trúc mạng này. Đầu ra mô phỏng
tuyến hiện tại lấy CHAU_DOC và CAN_THO theo mã trạm, sau đó nội suy dọc tuyến.
Dự báo đa trạm và kiểm định mực nước giữa tuyến có các dữ liệu đánh giá riêng.

Đầu ra dự báo giữ mốc nguồn từng trạm. Khi ghép đáy Hòn Dấu trên tuyến hiện tại,
sử dụng hồ sơ đối chiếu mốc Châu Đốc và Cần Thơ. Đánh giá cao độ tuyệt đối tại
Vàm Nao cần bổ sung hồ sơ mốc của trạm này, được ghi nhận trong manifest dữ liệu.

Ngoài Colab, điền `LOCAL_CSV_PATHS` ở notebook 01 và `LOCAL_PREPROCESSED_ZIP`
ở notebook 02. Môi trường cần numpy, pandas từ 2.2 và matplotlib.
Huấn luyện cần TensorFlow có hỗ trợ Keras và GPU tương thích khi REQUIRE_GPU=True.
