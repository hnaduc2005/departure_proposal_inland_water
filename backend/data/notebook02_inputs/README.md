# Notebook 02 input bundle

Bộ này chỉ lấy timestamp, station_name, water_level từ historical_water_level.csv; source và crawl_time không đi vào feature. Route profile v2 lấy mẫu 1 km, 119 route units, 236 cạnh có hướng và 5 trạm neo. Mỗi unit có chainage, tọa độ, độ sâu, cao độ đáy, bề rộng, dốc, hướng dòng, Manning, độ không chắc chắn và parameter_source. Nút trung gian là pseudo-target, không phải quan trắc độc lập; thay bằng khảo sát thực địa trước khi vận hành.
