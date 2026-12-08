# Mã nguồn Python

- `tool01_ldw/`, `tool02_fcw/`, `tool03_lka/`: ba module chạy chính, khởi động qua `../1_bat_tool/`.
- `adas_core/`: giao thức CYD, ghi hiệu năng, hỗ trợ âm thanh và các thành phần dùng chung.
- `hieu_chinh_va_day_lai/`: UI, xử lý ảnh OpenCV, ROI/BEV, YOLO và công cụ hiệu chỉnh.
- `cau_hinh/`: cấu hình hiệu chỉnh dùng bởi các Tool; giữ nguyên nội dung và đường dẫn tương đối.
- `nghien_cuu_yolo/`: nghiên cứu/huấn luyện, không phải Tool FCW đang chạy.
- `tool02_lo_trinh/`: module tích hợp lịch sử, giữ vì có phụ thuộc trong ADAS Core; không phải launcher chính.
- `tests/`: kiểm thử tự động.

Chỉ khởi chạy ứng dụng qua các BAT chính thức. Không chạy installer trong `saoluu/`.

Từ commit tổ chức thư mục này, các đường dẫn lịch sử `1_bat_tool/<module Python>` tương ứng với `ma_nguon/<module Python>`.
