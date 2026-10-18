# Báo cáo dữ liệu bổ sung cho GNN–LSTM mực nước Đồng bằng sông Cửu Long

Ngày truy cập và đóng gói: **24/08/2026**  
Phạm vi: Tân Châu, Châu Đốc, Vàm Nao, Mỹ Thuận, Cần Thơ; bbox xử lý `105.05–106.00°E, 10.00–10.86°N`.

## 1. Kết luận

Bộ dữ liệu bổ sung có thể dùng ngay đã được tải và chuẩn hóa trong thư mục này. Phần lõi nên dùng cho mô hình gồm:

1. **MRC river CSV làm hình học địa phương**, kết hợp **HydroRIVERS `NEXT_DOWN` làm hướng/topology**.
2. **HydroBASINS cấp 12** làm đơn vị gom mưa, đất, lớp phủ và các đặc trưng vùng đóng góp.
3. **NASA POWER IMERG ngày + MERRA-2/GEOS-IT giờ** làm biến động mưa.
4. **Copernicus DEM GLO-30** làm cao độ bề mặt và đặc trưng địa hình, nhưng không được coi là độ sâu sông.
5. **Vũng Tàu IOC/UHSLC** làm điều kiện biên triều sau khi chuẩn hóa datum và gắn mask thiếu dữ liệu.
6. **JRC Global Surface Water** chỉ làm proxy bề rộng/phân nhánh tương đối; không thay mặt cắt đo đạc.

Không tìm thấy bộ **độ sâu/mặt cắt khảo sát** nào vừa công khai, vừa tải trực tiếp được ngay cho toàn vùng 5 trạm. Vì vậy không nên tạo giả biến depth/cross-section. MRC PMFM hiện cũng ghi Tân Châu và Châu Đốc là **“No rated discharge”**; không được gọi lưu lượng HydroRIVERS/GloFAS là lưu lượng quan trắc tại hai trạm.

## 2. Dữ liệu đã đóng gói và kết quả kiểm tra

| Thành phần | Kết quả cục bộ |
|---|---|
| HydroRIVERS | 1.031 reach, 998 cạnh nội vùng có hướng; khoảng cách trạm–reach gần nhất 0,07–0,52 km |
| HydroBASINS L12 | 95 tiểu lưu vực, 74 cạnh nội vùng; ánh xạ đủ 5 trạm |
| IMERG ngày | 3.044 ngày × 5 trạm, 25/04/2018–24/08/2026; thiếu 2 ngày cuối mỗi trạm do độ trễ NRT |
| MERRA-2/GEOS-IT giờ | 73.056 giờ × 5 trạm; thiếu 48 giờ cuối; đã đổi đúng từ rate `mm/day` của response AG sang `mm/hour` bằng cách chia 24 |
| Mưa ô lưới trùng | Vàm Nao và Mỹ Thuận có chuỗi MERRA-2 giống hệt vì cùng ô lưới gốc 0,5° × 0,625° |
| Biên triều IOC Vũng Tàu | 54.406 giờ; 74,50% số giờ kỳ vọng; 3.026.738 mẫu phút hợp lệ được gom trung vị theo giờ |
| Khoảng trống triều lớn nhất | Sau 04:00 UTC 04/09/2022 đến trước 11:00 UTC 24/04/2024: thiếu 14.361 giờ |
| Cảm biến triều được chọn | `rad`: 51.072 giờ; `prs`: 628; `ra2`: 2.549; `enc`: 157; mã cảm biến được giữ theo từng giờ |
| JRC surface water proxy | Bề rộng hiệu dụng tương đối trong cửa sổ 500 m: khoảng 132–420 m tùy trạm; không phải bề rộng khảo sát |
| Kiểm định bundle | `processed bundle validation: OK` |

## 3. Bảng nguồn và mức ưu tiên

| Nguồn | Dữ liệu/phạm vi | Độ phân giải, tần suất, giai đoạn | Tải/API và chi phí | Vai trò | Mức cần thiết/trạng thái |
|---|---|---|---|---|---|
| [MRC GeoServer WFS](https://geo.mrcmekong.org/geo/mrc/ows?service=WFS&version=1.0.0&request=GetCapabilities) | `River_Mekong`, `River_maintributary`; hình học sông Hạ Mekong | Vector tĩnh; không công bố kỳ quan trắc trong layer | WFS công khai, không đăng nhập; cần dẫn nguồn MRC | Edge geometry, segment length, snapping | **BẮT BUỘC**; CSV đã có trong dự án |
| [HydroRIVERS v1.0](https://www.hydrosheds.org/products/hydrorivers) | Hướng `NEXT_DOWN`, chiều dài, khoảng cách, diện tích thượng lưu, cấp sông, lưu lượng trung bình mô hình; toàn cầu/Asia | Nền 15 arc-second (~500 m), reach trung bình 4,2 km; lưu lượng 1971–2000 | [ZIP Asia](https://data.hydrosheds.org/file/HydroRIVERS/HydroRIVERS_v10_as_shp.zip), miễn phí | Directed edge + reach node/edge features | **BẮT BUỘC**; đã tải/cắt |
| [HydroBASINS L12 v1.c](https://www.hydrosheds.org/products/hydrobasins) | Polygon tiểu lưu vực, Pfafstetter, `NEXT_DOWN`, diện tích, khoảng cách đến cửa | Vector tĩnh, nền 15 arc-second; cấp 12 | [ZIP Asia L12](https://data.hydrosheds.org/file/hydrobasins/standard/hybas_as_lev12_v1c.zip), miễn phí | Catchment node, directed basin edge, vùng gom mưa | **NÊN CÓ**; đã tải/cắt |
| [NASA POWER IMERG](https://power.larc.nasa.gov/docs/methodology/data/sources/) | Mưa vệ tinh GPM tại 5 trạm; toàn cầu | 0,1° (~10 km), ngày UTC; 2001–NRT | [Daily API](https://power.larc.nasa.gov/docs/services/api/temporal/daily/), miễn phí, không key | Dynamic node / antecedent rain | **NÊN CÓ**; đã tải 2018–2026 |
| [NASA POWER MERRA-2/GEOS-IT](https://power.larc.nasa.gov/docs/services/api/temporal/hourly/) | Mưa hiệu chỉnh theo giờ tại 5 trạm; toàn cầu | 0,5° × 0,625°, giờ UTC; 1981–NRT | Point API, miễn phí, không key | Dynamic node, lag/sum 1–24 h | **NÊN CÓ**; đã tải và sửa đơn vị |
| [Copernicus DEM GLO-30](https://registry.opendata.aws/copernicus-dem/) | DSM, cao độ bề mặt và slope; toàn cầu | 30 m, tĩnh; TanDEM-X chủ yếu 2011–2015 | Public S3, miễn phí, không AWS account | Static node, terrain/edge slope | **NÊN CÓ**; tile N10E105 đã tải |
| [JRC Global Surface Water](https://global-surface-water.appspot.com/download) | Tần suất có nước Landsat; proxy độ rộng/phân nhánh | 30 m; aggregate 1984–2021 trong tile đã tải; bản mới tới 2024 | GeoTIFF 10° × 10°, miễn phí, ghi nguồn EC JRC/Google | Static node/edge proxy | **TÙY CHỌN**; tile 100E–20N đã tải |
| [IOC Vũng Tàu](https://www.ioc-sealevelmonitoring.org/ssc/stationdetails.php?id=SSC-vung) | Mực nước biển tương đối từ nhiều cảm biến tại 10,34°N, 107,071°E | Danh nghĩa 1 phút, operational; bundle 2018–2026 | Public JSON API, miễn phí | Điều kiện biên hạ lưu | **NÊN CÓ**; đã tải theo tháng, có gap dài |
| [UHSLC Fast Delivery/RQ](https://uhslc.soest.hawaii.edu/erddap/tabledap/global_hourly_fast.html) | Mực nước tương đối theo giờ, QC cấp 1/2; Vũng Tàu ID 383 | Giờ; FD từ 16/10/2007 đến gần hiện tại | [CSV h383](https://uhslc.soest.hawaii.edu/data/csv/fast/hourly/h383.csv), miễn phí | Biên hạ lưu ưu tiên, đối chiếu IOC | **NÊN CÓ**; endpoint xác minh được nhưng host không kết nối từ workspace |
| MRC Rainfall/Runoff/Soil/Wetland/Irrigation/Landcover WFS | Mưa và runoff TB năm 1985–2020; đất; wetland 2020; tưới; landcover 2010 | Polygon tĩnh/climatology vùng Hạ Mekong | MRC WFS công khai | Static node/catchment | **TÙY CHỌN**; đã tải raw, mưa/runoff đã gán vào station features |
| [Copernicus GloFAS historical](https://ewds.climate.copernicus.eu/datasets/cems-glofas-historical?tab=overview) | Lưu lượng sông mô hình trung bình 24 h, runoff, soil wetness; toàn cầu | 0,05°, ngày; 1979–NRT | EWDS API; miễn phí nhưng cần account/token/chấp nhận license | Dynamic reach node, upstream boundary | **NÊN CÓ – bước 2**; chưa tải vì thiếu EWDS credential |
| [CHIRPS v3](https://chc.ucsb.edu/data/chirps3) | Mưa satellite + gauge trên đất liền | 0,05°, ngày/pentad/tháng; 1981–near present | Direct repository, miễn phí CC BY 4.0 | Mưa catchment thay thế/đối chứng | **TÙY CHỌN**; chưa tải vì trùng mục đích IMERG/MERRA |

Chi tiết máy đọc được, URL đầy đủ, trạng thái và file cục bộ nằm trong `sources.json`.

## 4. Cấu trúc GNN phù hợp với LSTM

### 4.1 Không dùng graph chỉ có 5 node nếu mục tiêu là điểm không có trạm

Để suy luận tại vị trí không có trạm, nên dùng **reach-as-node graph**:

- Mỗi reach HydroRIVERS/MRC là một node; bundle hiện có 1.031 reach trong AOI.
- Năm trạm chỉ là 5 node có nhãn mực nước, ánh xạ qua `station_nearest_reach_index`.
- Các node còn lại có static features và dynamic forcing nhưng `label_mask = 0`.
- Không được báo cáo “dự đoán tốt ở mọi điểm không trạm” nếu chưa đánh giá leave-one-station-out; 5 vị trí có nhãn vẫn là tập giám sát không gian rất nhỏ.

### 4.2 LSTM và GNN

Luồng đề xuất:

1. LSTM mã hóa lịch sử mực nước/mưa theo thời gian tại node có quan trắc hoặc tạo temporal embedding dùng chung.
2. GNN truyền thông tin qua graph sông bằng length, direction, discharge prior, upstream area và branch type.
3. Forecast head dự báo các horizon 15 phút tiếp theo. GNN bổ sung quan hệ không gian, không thay thế LSTM.

Vì vùng hạ lưu chịu triều và có thể có backwater/đảo chiều tức thời, nên từ mỗi cạnh thủy văn `u → v` tạo thêm cạnh message-passing ngược `v → u`, kèm feature `direction = +1/-1`. Hình học MRC phải được dùng để kiểm tra thủ công các nhánh sông Tiền–sông Hậu–Vàm Nao; không dựa hoàn toàn vào cây HydroRIVERS.

### 4.3 Feature cụ thể

**Node static**

- latitude/longitude dạng sin-cos hoặc tọa độ chuẩn hóa;
- Copernicus DSM elevation và slope có mask/cờ chất lượng;
- local/upstream catchment area, stream order, long-term discharge prior;
- annual MRC rainfall/runoff chỉ như climatology;
- JRC permanent-water fraction/effective-width proxy;
- Pfafstetter/HydroBASINS ID dùng để gom forcing, không đưa số ID thô như biến liên tục.

**Node dynamic**

- water-level history/LSTM embedding;
- MERRA-2 mưa giờ: rate `mm/hour`, rolling sum 1/3/6/12/24 giờ;
- IMERG ngày: tổng mưa ngày và antecedent 1/3/7 ngày;
- missing mask, source-age và grid-cell/shared-series flag;
- tide Vũng Tàu lagged/anomaly tại các node hạ lưu hoặc feature boundary riêng.

**Edge**

- length along river, downstream/upstream distance;
- hydrologic direction và reverse-message flag;
- elevation delta/slope chỉ khi giá trị ổn định;
- stream order, long-term discharge, branch/mainstem indicator;
- estimated travel-time/lag học được hoặc khởi tạo từ length và flow class.

**Boundary**

- UHSLC/IOC Vũng Tàu: anomaly hoặc z-score theo training split, không dùng absolute datum chung với MRC;
- GloFAS daily discharge nếu bổ sung: upstream boundary/model forcing, phải gọi đúng là **modelled discharge** và bias-correct nếu có số đo tin cậy.

## 5. Đồng bộ thời gian và chống rò rỉ dữ liệu

- Tất cả timestamp cục bộ đã chuẩn hóa UTC. Chỉ đổi sang `Asia/Ho_Chi_Minh` ở lớp hiển thị.
- MERRA-2: giữ rate `mm/hour` cho bốn bước 15 phút hoặc tính rolling sum trên trục giờ rồi join; không cộng cùng một giá trị 4 lần như bốn tổng mưa độc lập.
- IMERG: không lặp tổng mưa ngày thành 96 “lượng mưa 15 phút”. Dùng như daily context/antecedent total.
- Triều: nội suy quan trắc giờ xuống 15 phút chỉ hợp lệ cho **quá khứ đến thời điểm phát hành**. Không đưa mực triều quan trắc tương lai vào forecast test; đó là leakage. Với horizon tương lai, dùng harmonic/forecast tide hoặc chỉ các lag quá khứ.
- Khoảng trống IOC 2022–2024 phải có mask hoặc loại khỏi window; tuyệt đối không nội suy xuyên 14.361 giờ.
- Chuẩn hóa mean/std, bias correction và mọi imputation chỉ fit trên training split.

## 6. Đánh giá tối thiểu

1. Temporal split theo các block liên tục: train → validation → test; không shuffle từng timestamp.
2. **Leave-one-station-out**: lần lượt ẩn toàn bộ Tân Châu, Châu Đốc, Vàm Nao, Mỹ Thuận, Cần Thơ và suy luận như một điểm không trạm.
3. Baseline bắt buộc: persistence, LSTM-only, spatial interpolation, LSTM+GNN.
4. Báo cáo theo station và horizon: MAE, RMSE, NSE/KGE, sai số đỉnh và lệch thời gian đỉnh.
5. Ablation: bỏ topology; bỏ rain; bỏ tide; bỏ DEM/width proxy; bỏ discharge prior. Chỉ giữ feature giúp ổn định trên nhiều station/horizon.

## 7. Những nguồn không đưa vào nhóm “dùng ngay”

- **Bathymetry/cross-section MRC**: portal mô tả có dữ liệu hình học, nhưng không tìm thấy layer WFS/cổng tải trực tiếp ổn định cho AOI; `DeepPool` trả rỗng trong bbox. Không đưa vào bundle.
- **MRC observed discharge tại 5 trạm**: Swagger/Data Portal có khái niệm hydromet/discharge nhưng endpoint không truy cập ổn định từ môi trường này; PMFM ghi Tân Châu/Châu Đốc không có rated discharge hiện tại. Không coi là nguồn có thể thu ngay.
- **GRWL river width**: nguồn khoa học tốt nhưng gói vector toàn cầu khoảng 3,1 GB; JRC tile 92 MB dễ tải/cắt hơn cho proxy cục bộ. Chỉ tải GRWL nếu thật sự cần benchmark width.
- **ERA5-Land/Copernicus Marine**: hữu ích nhưng cần account/API credential; không ưu tiên khi NASA POWER và IOC/UHSLC đã đáp ứng biến mưa/biên.

## 8. Tái tạo bundle từ các file raw đã tải

Từ thư mục gốc dự án:

```powershell
python -m pip install -r backend/requirements-data.txt
python backend/scripts/collect_gnn_supplemental.py download-rain --start 20180425 --end 20260824
python backend/scripts/collect_gnn_supplemental.py download-tide --start 20180425 --end 20260824
python backend/scripts/collect_gnn_supplemental.py subset-hydrorivers
python backend/scripts/collect_gnn_supplemental.py subset-hydrobasins
python backend/scripts/collect_gnn_supplemental.py process-static
python backend/scripts/collect_gnn_supplemental.py validate
python backend/scripts/collect_gnn_supplemental.py inventory
```

Raw downloads nằm trong `raw/`; bản đã cắt/đóng gói cho mô hình nằm trong `processed/`. File `inventory.json` chứa kích thước và SHA-256 để kiểm tra tái lập.
Các file tĩnh HydroRIVERS, HydroBASINS, Copernicus DEM và JRC đã có sẵn trong `raw/`; URL tải trực tiếp để dựng mới hoàn toàn được lưu trong `sources.json`.
