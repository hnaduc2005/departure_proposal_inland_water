# Hai notebook LSTM Châu Đốc và Cần Thơ

Hai notebook được lưu chưa chạy: không có output, trọng số hoặc kết quả huấn luyện.

## 1. Tiền xử lý

Mở `01_preprocess_2stations_csv.ipynb` trên Google Colab, chạy lần lượt các ô và
upload một CSV gộp hai trạm hoặc hai CSV riêng. Dùng các CSV mới tải từ MRC:
`water_levels_2stations_20180425_20261120.csv`, hoặc hai tệp theo từng trạm.

Mặc định giữ đúng thứ tự **CHAU_DOC, CAN_THO**, bước 15 phút, lịch sử 72 giờ,
dự báo 24 giờ. Đơn vị đầu vào m. Timestamp epoch milliseconds và offset UTC trong
CSV MRC được đối chiếu; nếu CSV không có offset, phải kiểm tra cấu hình múi giờ.

Notebook chuẩn hóa tên trạm, đơn vị và thời gian, gắn cờ bản ghi lỗi, xử lý trùng,
giữ khoảng trống và chỉ lấy đúng các mốc trên lưới. Dữ liệu thiếu không được nội
suy hoặc điền 0. Cửa sổ phải đủ dữ liệu cả hai trạm, nằm trọn trong một tập thời
gian 70/15/15. Scaler chỉ fit trên quan trắc thuộc train. Khoảng [-5,6] m là QC
nghiên cứu có thể chỉnh, không phải giới hạn thủy văn chính thức.

Tải `preprocessed_2stations.zip` khi notebook xuất xong. Gói có NPZ, timeline CSV,
hồ sơ kiểm tra từng bản ghi, scaler, cấu hình, manifest SHA-256 và CSV gốc nếu giữ
tùy chọn mặc định. Chỉ số cửa sổ được lưu thay vì lặp toàn bộ X/y ra đĩa.

## 2. Huấn luyện sau

Mở `02_train_lstm_2stations.ipynb`, upload ZIP từ bước 1. Notebook kiểm tra checksum,
timeline, mask, scaler train-only, thứ tự trạm và ranh giới cửa sổ trước khi dùng.

**RUN_TRAINING mặc định False**. Khi sẵn sàng, bật GPU T4 trên Colab, đặt biến này
thành True rồi chạy notebook từ đầu. Khi False, các ô huấn luyện/đánh giá/xuất
model được bỏ qua; TensorFlow cũng chưa được import.

Mô hình: hai lớp LSTM 64/32, Dense, dropout 0.1; Adam với clipnorm, checkpoint theo
validation, early stopping và giảm learning rate. Đầu vào mặc định **[288,2]**,
đầu ra **[96,2]**. Train lấy thưa cửa sổ 1 giờ theo cấu hình; validation/test lấy
thưa tối thiểu 24 giờ để các khoảng mục tiêu không chồng nhau. Test được dùng sau
khi chọn checkpoint bằng validation. Có baseline giữ nguyên giá trị cuối và lặp
chu kỳ 24 giờ; MAE/RMSE/R² được tính theo mét cho từng trạm và các mốc dự báo.

Sau khi huấn luyện hoàn tất mới có `lstm_2stations_model.zip`, gồm checkpoint
`.keras`, scaler, contract, metrics, dự báo test và lịch sử loss. Mỗi lần chạy có
thư mục riêng để giữ các kết quả cũ. Gói model hai trạm cần adapter riêng để tích
hợp runtime năm trạm hiện tại của ứng dụng. Các notebook này dự báo tại hai trạm;
chưa huấn luyện mô hình nội suy mực nước giữa hai trạm.

## Kiểm tra khi tạo notebook

Đã kiểm tra cú pháp các ô, trạng thái chưa chạy và logic xử lý bằng dữ liệu kiểm
thử riêng: UTC/giờ Việt Nam, đổi đơn vị, dữ liệu trùng/mâu thuẫn, khoảng trống,
không rò rỉ tập test vào scaler, checksum và ZIP an toàn. Không chạy TensorFlow
hoặc model.fit trong quá trình tạo tệp.

Đã đối chiếu riêng các hàm tiền xử lý với 445.036 bản ghi CSV MRC: không lệch
timestamp, giữ 735 điểm ngoài lưới trong hồ sơ kiểm tra và thu được 103.655 cửa sổ
train, 38.146 validation, 32.182 test. Việc kiểm tra này không thực thi notebook,
không import TensorFlow và không chạy huấn luyện.
