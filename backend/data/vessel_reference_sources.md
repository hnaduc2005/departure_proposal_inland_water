# Nguồn thông số phương tiện tham chiếu

Ngày đối chiếu nguồn: 25/10/2026. Đơn vị kích thước: mét.

| Hồ sơ | Tải trọng (tấn/DWT) | Dài | Rộng | Mớn nước | TEU | Nguồn |
|---|---:|---:|---:|---:|---:|---|
| v1 | 1000 | 60 | 10 | 3.3 | Không công bố | [MRC 2023, Bảng 40](https://staging.mrcmekong.org/?document_id=01FKR5T6KMGCYMUNW6VJAISYUFWYJZXR5H&download_document=1&name=Standardization-of-a-vessel-and-waterway-classification-in-the-MRC.pdf#page=66) |
| v2 | 1500 | 60 | 11.5 | 3.6 | 73 | [JICA 2013, Bảng 3.3-33](https://openjicareport.jica.go.jp/pdf/12129292_02.pdf#page=106) |
| v3 | 2000 | 59.5 | 11.6 | 3.9 | Không công bố | [MRC 2023, Bảng 40](https://staging.mrcmekong.org/?document_id=01FKR5T6KMGCYMUNW6VJAISYUFWYJZXR5H&download_document=1&name=Standardization-of-a-vessel-and-waterway-classification-in-the-MRC.pdf#page=66) |
| v4 | 3000 | 85 | 11.5 | 3.6 | 137 | [JICA 2013, Bảng 3.3-33](https://openjicareport.jica.go.jp/pdf/12129292_02.pdf#page=106) |

## Phạm vi áp dụng

- MRC: trang in 53, trang PDF 66, bảng phân lớp phương tiện Việt Nam dựa trên tàu đăng ký dọc Mekong (dữ liệu nhóm công tác tháng 01/2019). Sà lan hàng v1/v3 không được gán sức chở container khi bảng không công bố.
- JICA: trang in 3-80, trang PDF phần 02 số 106. Hồ sơ 1.500 DWT là trung bình sà lan container ghé cảng; hồ sơ 3.000 DWT là trung bình thiết kế giữa phương tiện hiện hữu và sà lan lớn tương lai. Không trình bày như số đo một tàu có số đăng ký.
- Từng bộ dài/rộng/mớn nước lấy từ cùng một hàng. Các giá trị này thay thế hồ sơ chỉ có DWT/mớn nước trước đây; không nội suy kích thước theo DWT.
- Tốc độ v1–v4 lần lượt 15/14/13/12 km/h là tham số kịch bản trong khoảng tốc độ đội tàu được trích dẫn trước đây; không phải tốc độ chính thức cho từng hồ sơ. UKC 0,30 m và công thức squat là giả định nghiên cứu.
- [Báo cáo World Bank về vận tải ĐBSCL](https://documents1.worldbank.org/curated/en/659001594135398778/pdf/Mekong-Delta-Transport-Infrastructure-Development-Project-Beneficiary-Impact-Assessment-Consolidated-Report.pdf).
- Khi có hồ sơ tàu cụ thể, nhập hồ sơ đó và ghi nguồn; không tự ghi đè những hồ sơ người vận hành đã chỉnh sửa.

## Đáy luồng giả định

Bộ đáy luồng giả định của hành lang r1 được hạ cao độ thêm 2,30 m so với blueprint ban đầu, cân lại từ kịch bản 2,50 m sau đối chiếu các cửa sổ khởi hành lịch sử 01–03/09/2026. Khoảng cao độ mặc định là −3,85…−3,19 m, giữ chênh lệch địa hình và nút thắt. Cao độ đáy nhập riêng được ưu tiên và không bị hạ thêm. Điều chỉnh này không xuất phát từ nguồn MRC/JICA về kích thước tàu; chưa phải đáy khảo sát. Chi tiết tại `reference_inputs.json#route_bathymetry_assumption`.

## Chạy lịch sử

Model đang kích hoạt được chạy lại với cửa sổ quan trắc kết thúc trước giờ khởi hành. Kết quả mang nhãn HISTORICAL, không được dùng thay thế dự báo trực tiếp hoặc đưa vào chỉ số sai số vận hành. Model hiện tại có thể đã được huấn luyện trên dữ liệu cùng giai đoạn; việc tái dựng không tự chứng minh chất lượng dự báo ngoài mẫu.
