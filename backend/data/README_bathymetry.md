# Đọc trực tiếp dữ liệu đáy sông Shapefile

Mở **Cài đặt → Dữ liệu đáy sông** để xem nguồn khảo sát, số điểm hợp lệ,
các bản ghi mẫu và tra cứu điểm đo gần một tọa độ WGS84. Backend đọc trực tiếp
bộ Shapefile trên máy chạy backend; không cần chuyển sang CSV/JSON và không
ghi vào tệp nguồn. Đọc lần đầu bộ Hull khoảng 560.000 điểm mất vài giây;
các lần sau dùng bộ nhớ đệm, tự nạp lại khi tệp nguồn thay đổi.

## Cấu hình

Cài `backend/requirements.txt` vào môi trường Python chạy backend. Ví dụ Windows:

```powershell
.\.venv\Scripts\python.exe -m pip install -r backend\requirements.txt
.\.venv\Scripts\python.exe -m uvicorn backend.app.main:app --reload --host 127.0.0.1 --port 8000
```

Tệp `backend/data/bathymetry_source.json` dùng đường dẫn tương đối tới bộ khảo sát
đóng kèm trong `backend/data/bathymetry/`. Bộ này gồm nguyên bản `.shp`, `.shx`,
`.dbf`, `.prj` và `.CPG` từ University of Hull, khảo sát năm 2018, giấy phép
CC BY-NC-SA 4.0. Backend trên Windows và Linux đọc cùng các tệp này.
Nếu dùng `NCKH_DATA_DIR`, đặt cấu hình này trong thư mục dữ liệu tương ứng.
Đổi `path` nếu di chuyển bộ dữ liệu; đường dẫn tương đối tính từ thư mục
chứa tệp cấu hình. Frontend không gửi đường dẫn tệp tùy ý cho backend.

Giữ chung các tệp cùng tên `.shp`, `.shx`, `.dbf`, `.prj` và `.cpg` nếu có.
Thiếu hệ tọa độ hoặc cột cao độ sẽ báo lỗi, không tự đoán. Adapter hiện hỗ trợ
Shapefile điểm POINT, POINTZ và POINTM. Cột cao độ được khai báo bằng
`elevation_field`; các giá trị của cột này phải có đơn vị mét.

Bộ dữ liệu người dùng cung cấp:

- `VMD_Channel_BedLevels_2018.shp`: 559.577 điểm POINTZ.
- Hệ tọa độ ngang trong `.prj`: WGS84 / UTM zone 48N, EPSG:32648.
- Cao độ lấy từ cột `Z_HonDau_m`, theo Hòn Dấu; không dùng thay thế bằng
  giá trị Z hình học đã làm tròn trong `.shp`.
- Năm khảo sát: 2018. Nguồn: [University of Hull](https://api.library.hull.ac.uk/hydra-contents/hull-17952/).
- Mốc cao độ và giấy phép CC BY-NC-SA 4.0 được đối chiếu từ metadata công bố
  [solr.xml](https://api.library.hull.ac.uk/hydra-contents/hull-17952/solr.xml).
  `.prj` chỉ mô tả hệ tọa độ ngang, không xác nhận mốc cao độ đứng.

## API chỉ đọc

- `GET /api/bathymetry`: metadata, trạng thái đọc và 5 điểm mẫu.
- `GET /api/bathymetry/points?west=105.1&south=10.6&east=105.2&north=10.8&limit=500`:
  lọc theo khung kinh độ/vĩ độ WGS84. Trả số điểm khớp và cờ lấy mẫu;
  tối đa 2.000 điểm hiển thị, không ảnh hưởng dữ liệu nguồn.
- `GET /api/bathymetry/nearest?latitude=10.7053&longitude=105.1335&radius_m=200`:
  trả điểm đo gần nhất trong bán kính (tối đa 2.000 m), khoảng cách, mốc cao độ
  và năm khảo sát. Ngoài bán kính trả `point: null`, không ngoại suy.

## Phạm vi sử dụng

API tra cứu riêng đánh dấu `used_in_assessment: false`: một điểm tra cứu không
tự tham gia tính UKC. Mô phỏng và đề xuất dùng bộ ghép tuyến riêng được cấu hình
trong `simulation_survey.json`; xem [hướng dẫn tích hợp](README_simulation_survey.md).
Độ phủ, mốc cao độ và điều kiện đánh giá nằm trong `route.surveyIntegration`.
Mặc định đã bật hiển thị dữ liệu đo, nhưng chưa tính độ sâu/UKC vì chưa xác minh
chuyển mốc nước. Điểm gần nhất không đại diện cho toàn mặt cắt hay điểm nông nhất
dưới thân tàu. Dữ liệu không chứa vận tốc hoặc hướng dòng chảy.
