# VnTools Pro — Office.js Add-in (Thay thế VnTools-Excel / vtool)

Bộ Add-in Web hiện đại chạy trên **Excel Desktop (Windows/Mac)** và **Excel trên Web** mà không cần macro VBA (`.xlam`), được host trực tiếp trên GitHub Pages:
- **Task Pane Preview:** https://maivinh1302.github.io/chanh-dien-ai-pro/addin-vntools/taskpane.html
- **Manifest XML:** `addin-vntools/manifest.xml`

## Tính năng chính
1. **Đọc số thành chữ chuẩn tiếng Việt:**
   - Hỗ trợ hàm Excel trực tiếp `=VNTOOLS.DOCSO(A1)` hoặc `=VNTOOLS.DOCSO(A1, "USD")`.
   - Hỗ trợ nút bấm đọc hàng loạt sang cột kế bên.
2. **Xử lý văn bản & Chuyển mã Font:**
   - Đổi chữ `HOA`, `thường`, `Hoa Đầu Từ`, `Hoa đầu câu`.
   - Bỏ dấu tiếng Việt (`=VNTOOLS.BODAU(A1)`), xóa khoảng trắng thừa.
   - Chuyển **TCVN3 (ABC) → Unicode** (`=VNTOOLS.TCVN3_TO_UNICODE(A1)`) và **VNI-Windows → Unicode** (`=VNTOOLS.VNI_TO_UNICODE(A1)`).
3. **Tách / Gộp Họ Tên & Ô:**
   - Tách Họ đệm & Tên (`=VNTOOLS.TACH_HO`, `=VNTOOLS.TACH_TEN`), gộp ô không mất dữ liệu, đánh STT tự động, Paste Values.
4. **Cá nhân hóa:**
   - Đổi tên thương hiệu, phụ đề và đơn vị mặc định trực tiếp trong tab **Cá Nhân** (lưu trên `localStorage`).

## Hướng dẫn nạp vào Excel (1 phút)
### Cách 1: Excel trên Web (Nhanh nhất)
1. Mở [Excel Online](https://excel.office.com) và tạo một bảng tính mới.
2. Vào **Home → Add-ins → More Add-ins → My Add-ins → Upload My Add-in**.
3. Chọn tệp `manifest.xml` trong thư mục `addin-vntools/` → Bấm **Upload**.
4. Tab **VnTools Pro** sẽ xuất hiện trên thanh Ribbon!

### Cách 2: Excel Desktop trên Windows (Shared Folder Catalog)
1. Tạo 1 thư mục chia sẻ trên máy (ví dụ `C:\OfficeAddins\`) và copy tệp `manifest.xml` vào đó.
2. Chuột phải thư mục → **Properties → Sharing → Share...** (chia sẻ cho chính user của bạn) và copy đường dẫn mạng (vd `\\TenMay\OfficeAddins`).
3. Mở Excel → **File → Options → Trust Center → Trust Center Settings → Trusted Add-in Catalogs** → Dán đường dẫn `\\TenMay\OfficeAddins` vào **Catalog Url** → Bấm **Add catalog** → Tick **Show in Menu** → OK và mở lại Excel.
4. Vào **Insert / Home → Add-ins → Shared Folder** → Chọn **VnTools Pro (Office.js)**.
