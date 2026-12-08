# Thành phần dùng chung

- adas_core/: giao thức CYD, logger, audio, hỗ trợ dùng chung.
- hieu_chinh_va_day_lai/: camera, ROI, BEV, UI và thuật toán ảnh dùng chung.
- tool_launcher.py, tool_camera.py: launcher và camera.
- tests/: kiểm thử tự động.
- tool02_lo_trinh/: module tích hợp lịch sử, không phải điểm chạy chính; giữ để tránh phá phụ thuộc cũ.
- tools/: kết nối và cấu hình thiết bị.

Mã chính LDW/FCW/LKA ở các thư mục chức năng cấp gốc. Cấu hình hiệu chỉnh và trọng số mô hình ở data_chay/.
