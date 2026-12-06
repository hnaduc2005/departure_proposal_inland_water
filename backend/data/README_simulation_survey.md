# Tích hợp tuyến và đáy vào mô phỏng

`simulation_survey.json` bật nguồn đo cho tuyến `r1`. Cả mô phỏng, phân tích và
đề xuất giờ khởi hành dùng `JourneyContext` và cùng phiên bản nguồn.

## Dữ liệu đã nối

### Cập nhật ghép theo vệt tàu 30/11/2026

Cấu hình hiện hành chọn `VESSEL_CORRIDOR_TIN` thay cho cực đại trong vòng
bán kính 200 m. `corridor_bed.py` nội suy mặt TIN có hỗ trợ và cắt từng tam
giác với dải rộng bằng B của tàu. Lấy đúng cực đại trên các đa giác giao;
điểm nông ngoài dải không bị gán trực tiếp vào đáy dưới thân tàu. Mỗi ô dọc
tối đa 50 m, chèn đỉnh gấp khúc của tuyến. Dải cần phủ hoàn toàn bởi các tam
giác hợp lệ; khoảng trống, tam giác quá dài và ngoại suy đều để thiếu.
Các đỉnh hỗ trợ tối đa 200 m từ ô; cạnh tam giác tối đa 400 m. Đoạn kiểm tra
được mở rộng thêm L/2 ở mỗi đầu, giới hạn trong tuyến. Đáy vẽ tại tim và
cực đại dưới bề ngang được trả riêng trong `sampledBed.samples`.

Với tàu B=10 m, bộ hiện tại hỗ trợ 265/2.325 ô, khoảng 11,4% chiều dài.
Đây là độ phủ đầy đủ bề ngang dải dưới điều kiện TIN, khác độ phủ điểm lân
cận 53,2% của phép tra cứu cũ bên dưới. Bật nối khoảng trống là một giả định
của kịch bản, không làm tăng độ phủ dữ liệu đo. Nguồn điểm gốc và hình học
tuyến tham chiếu được giữ nguyên.

Các số liệu/phép ghép bán kính sau đây mô tả phiên bản trước và nguồn gốc dữ liệu.

- `survey_routes/r1.json`: tuyến tham chiếu HydroRIVERS, 107 đỉnh, khoảng
  110,906 km theo WGS84/UTM 48N. Không phải tim luồng hàng hải được khảo sát.
  Hai đầu là hình chiếu trạm lên nguồn: Châu Đốc cách khoảng 73,1 m, Cần Thơ
  khoảng 302,9 m. Chiều dài tham chiếu này dùng cho ETA; không ghi đè 118 km
  trong cấu hình tuyến cũ của cơ sở dữ liệu.
- Điểm đáy đọc trực tiếp bằng cấu hình `bathymetry_source.json`, không sửa
  Shapefile ở `D:/DATANC`. Cột `Z_HonDau_m`, khảo sát năm 2018, mốc Hòn Dấu.
- Bước mẫu mặc định 250 m, bán kính 200 m, nút đánh giá mỗi 5 km.
  Có 445 mẫu, 276 mẫu có điểm đo gần. Độ phủ khoảng 53,2% lý trình, tính theo
  chiều dài giữa **hai mẫu liên tiếp đều có điểm hỗ trợ**, không lấy tỷ lệ số mẫu.
  Số liệu sẽ tự tính lại khi đổi nguồn/cấu hình.
- Mặt cắt dọc và biểu đồ dùng cao độ điểm đo gần nhất ở mỗi mẫu. Khoảng trống
  giữ `null`, không kéo đường qua khoảng trống. Có đường nối nội suy giữa các
  mẫu được hỗ trợ; không coi chúng là quan trắc mới tại tim tuyến.
- Đánh giá đoạn dùng **cao độ lớn nhất (nông nhất)** trong tất cả điểm tìm thấy
  ở các mẫu của đoạn. Chỉ một mẫu thiếu cũng làm UKC của đoạn thiếu. Đây là
  phép kiểm tra trên lưới mẫu, chưa chứng minh đáy liên tục giữa các điểm đo.

Chưa có mặt cắt ngang đo đạc liên tục, cao độ đáy kết cấu cầu, vận tốc/hướng dòng chảy,
hoặc thông báo luồng chính thức dạng hình học. Không dựng các dữ liệu này từ
lưu lượng hay điểm đáy. Bờ, bề rộng cảnh, tốc độ và công thức squat là giả định.
Mặt cắt ngang được **tái dựng** từ nhiều điểm đo XY/Z bằng TIN có giới hạn hỗ trợ,
không kéo ngang một cao độ duy nhất thành địa hình cả mặt cắt.

## Mặt cắt tái dựng và giao diện

`reconstructed_sections.py` tạo 445 vị trí dọc tuyến (250 m), mỗi vị trí có 41
mẫu ngang từ −1.000 đến +1.000 m (50 m). Dùng 60.463 điểm khảo sát gần tuyến;
chọn cao độ nông hơn khi có trùng XY. Nội suy tuyến tính trong tam giác TIN;
không ngoại suy ngoài bao lồi, không dùng tam giác có cạnh lớn hơn 500 m, và
mọi đỉnh hỗ trợ phải nằm trong 300 m tính từ vị trí lấy mẫu. Với nguồn hiện tại,
1.642/18.245 ô được hỗ trợ. Dải 2 km bao gồm cả đất/bờ ngoài vùng đo nên tỷ lệ
ô này không phải độ phủ luồng có thể chạy tàu.

Kết quả nằm ở `longitudinalProfile.reconstructedBed`, tách khỏi `bed` đo đạc và
`sampledBed` dùng tra cứu dọc tuyến. **Không thay đáy/các điều kiện đánh giá UKC**.
Tệp xuất JSON/NPZ và metadata trong `outputs/reconstructed_sections_chau_doc_can_tho_2018/`;
tái lập bằng `python backend/scripts/build_reconstructed_sections.py`.

Giao diện mặc định hiển thị mặt cắt 2D dọc/ngang, điểm đo gốc và vùng thiếu dữ
liệu, có thanh chọn lý trình. Chế độ 3D vẽ các mảnh mặt đáy có hỗ trợ. Khi chưa
có mặt nước đủ điều kiện, tàu được đặt trên mặt phẳng **minh họa 0 m Hòn Dấu**,
có nhãn rõ; không dùng mặt phẳng này tính độ sâu/UKC hoặc phát hiện mắc cạn.
Biểu đồ 2D vẫn hoạt động khi thiết bị không hỗ trợ WebGL.

## Mốc nước và UKC

Sau đối chiếu ngày 20/11/2026, `water_alignment` đã ghi bốn mục tham chiếu
Tân Châu, Châu Đốc, Mỹ Thuận, Cần Thơ với hệ số cộng **0,000 m**. Vàm Nao chưa
đủ căn cứ mốc 0 nên không có mục hệ số; IDW 5 trạm vẫn `datumAligned: false`.
Xem `water_datum_evidence.json` và báo cáo
`outputs/water_datum_audit_20261120/README_VI.md`. Đây là đối chiếu tài liệu và
số liệu, không chứng nhận lịch sử mọi cảm biến. Vẫn xem được đáy và dự báo ở mốc gốc,
nhưng **độ sâu, UKC, mắc cạn và mặt nước đánh giá để trống**. Tàu 3D minh họa
vẫn có thể hiển thị trên mặt phẳng tham chiếu, không mang kết luận khoảng hở. Mực
nước không ghép lên trục cao độ Hòn Dấu trước khi xác minh. Toàn tuyến vẫn cho
phát vị trí tàu theo lý trình để xem hành trình; không xếp hạng là chuyến đạt.

Khi có tài liệu xác minh, cấu hình chuyển mốc cho **đủ năm trạm** đang được IDW
vận hành sử dụng (`tc`, `cd`, `vn`, `mt`, `ct`):

```json
{
  "verified": true,
  "target_datum": "Hon Dau mean sea level",
  "stations": {
    "cd": {
      "offset_to_bed_datum_m": 1.23,
      "evidence": "Ví dụ cấu trúc; thay bằng tài liệu xác minh, số trang và mốc trạm"
    }
  }
}
```

Ví dụ này **không phải cấu hình đủ và không được dùng số 1,23 m cho dữ liệu thật**.
Thêm đủ năm trạm với số đo và nguồn riêng. Quy ước:
`H_HonDau = H_model_goc + offset_to_bed_datum_m`. Dịch cả dự báo trung tâm, cận
dưới, cận trên tại từng trạm **trước IDW**. Không sửa bản ghi dự báo trong DB.
Tên mốc đích phải khớp chính xác cấu hình đáy. Không tự coi offset là 0.
Hiện còn thiếu hồ sơ mốc/cảm biến của chuỗi telemetry Vàm Nao. Không được tự
thêm Vàm Nao = 0 để vượt điều kiện đủ năm trạm. Metadata thiếu không phải số 0.

Sau khi đủ mốc nước, đoạn thiếu mẫu vẫn không có UKC; các đoạn đủ mẫu chỉ trả
đánh giá **nghiên cứu**, chưa kiểm chứng bề ngang hay biến động đáy 2018–hiện tại.
Nguồn điểm riêng trong `/api/bathymetry/nearest` vẫn ghi `used_in_assessment: false`;
đánh giá tuyến có quy tắc và nguồn riêng ở `route.surveyIntegration`.

## Vận hành và tái lập

- Cài `backend/requirements.txt`, khởi động lại backend rồi chạy lại mô phỏng.
  Đọc toàn bộ Shapefile và dựng chỉ mục lần đầu có thể mất vài chục giây;
  những lần sau dùng cache theo phiên bản nguồn, tệp hình học và cấu hình.
- Mất tệp nguồn hoặc cấu hình sai: không tự quay về đáy giả định để tính UKC.
- Thay cấu hình/nguồn làm đổi `contextVersion`; phương án cũ phải phân tích lại.
- Muốn quay về chế độ giả định có nhãn rõ ràng: đặt `enabled: false`.
- Tái dựng hình học bằng `backend/scripts/build_simulation_route.py` trong
  môi trường data tooling có `networkx`, `shapely`, `pyproj`, `pyshp`, `numpy`.
  Script dùng các cạnh của nguồn, không tự nối khe hở. Đường đi theo đỉnh thực
  loại nhánh hạ lưu thừa tại chỗ hợp lưu gần Cần Thơ, thay vì nối đủ các tâm reach.
- Kiểm tra: `pytest backend/tests/test_survey_route.py`,
  `node --test tests/longitudinalSimulation.test.mjs`, `npm run build`.

Nguồn: [HydroRIVERS v1.0](https://www.hydrosheds.org/products/hydrorivers),
[Hull hull:17952](https://api.library.hull.ac.uk/hydra-contents/hull-17952/).
Giấy phép đáy: CC BY-NC-SA 4.0; giữ thông tin nguồn khi chia sẻ đầu ra.
