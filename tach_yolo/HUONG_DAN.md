# Tách mục Nhận diện YOLO khỏi Tool 1

1. Giải nén ZIP để có thư mục `tach_yolo`, rồi đặt thư mục đó ngang hàng với `1_bat_tool` đang dùng. Ví dụ, file cài nằm ở `D:\chat_lol\tach_yolo\AP_DUNG_TACH_YOLO.bat`.
2. Đóng Tool 1 và chạy `AP_DUNG_TACH_YOLO.bat`. File này sao lưu mã hiện tại trong `saoluu\tach_yolo_...` và chỉ gỡ nút YOLO trên thanh công cụ của Tool 1.
3. Mở Tool 1 bằng file BAT cũ. Mở mục YOLO riêng bằng `1_bat_tool\02_NHAN_DIEN_YOLO.bat`.

Tool YOLO riêng dùng bộ ảnh mẫu và trọng số hiện có của dự án. Có thể thêm ảnh, chuyển nhóm đối tượng, mở video và đóng video để quay lại bộ ảnh mẫu. Chọn **Nhận diện** trong khung video để chạy YOLO. Cửa sổ này làm việc với ảnh và video đã lưu.

Cấu hình ROI/BEV, các chế độ nhận diện làn, Canny, lọc vạch trắng và code tích hợp xe của bản hiện tại được giữ nguyên. Bản cài tác động lên thư mục `1_bat_tool` ngoài cùng.
