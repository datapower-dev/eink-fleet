# Eink Fleet

Quản lý nhiều màn hình Eink Clock (dòng `EINK-Vxxx-42000`, 4.2 inch 400×300 đen/trắng/đỏ, chip Renesas DA14585) từ máy tính Windows qua Bluetooth LE, thay cho app điện thoại.

Mỗi thiết bị có 5 ô nội dung (Slot 1–5). Ứng dụng gán nội dung cho từng ô, tự vẽ lại và gửi theo lịch.

## Chức năng

- **Danh mục thiết bị:** quét Bluetooth, thêm thiết bị, đặt tên gợi nhớ, mã máy và ghi chú.
- **Nội dung theo từng ô:**
  - Ảnh tĩnh (JPG, PNG, HEIC…), tự chuyển sang đen/trắng/đỏ.
  - Bảng giá sản phẩm: tên, mã, nhãn hàng, bảo hành, giá gồm VAT, logo nhóm sản phẩm. Dữ liệu nhập từ CSV/Excel theo mã máy.
  - Mức dùng Claude Code: token và số lượt trong 5 giờ, hôm nay, 7 ngày, tính từ nhật ký cục bộ `~/.claude/projects` (không phải % quota chính thức).
- **Lịch cập nhật:** mỗi ô có chu kỳ riêng; nội dung không đổi thì không gửi lại để đỡ hao màn eink.
- **Điều khiển thiết bị:** đặt giờ, đọc trạng thái, chuyển màn hình, đặt thời lượng xoay vòng.
- **MCP:** máy chủ MCP để Claude điều khiển cả hệ thống.
- **Web Bluetooth:** `web/webbluetooth.html` là trang đơn lẻ điều khiển một thiết bị ngay trong Chrome/Edge, không cần cài gì.

## Cài đặt và chạy

Cần Windows 10/11 có Bluetooth và Python 3.12 trở lên.

```powershell
.\start.ps1
```

Lần đầu script tạo môi trường ảo và cài thư viện, sau đó mở `http://127.0.0.1:8765`. Ứng dụng chỉ nghe trên máy cục bộ.

Thiết bị chỉ nhận một kết nối Bluetooth: hãy đóng app điện thoại trước khi quét hoặc gửi.

## Bảng giá

File CSV hoặc `.xlsx`, dòng đầu là tên cột (xem `samples/bang-gia-mau.csv`):

| Cột | Bắt buộc | Ghi chú |
|---|---|---|
| Mã máy | có | Trùng với mã máy của thiết bị trong danh mục |
| Tên | có | Tên sản phẩm |
| Mã | | Mã sản phẩm |
| Nhãn hàng | | |
| Nhóm | | Nhóm sản phẩm, dùng để chọn biểu tượng |
| Bảo hành | | Ví dụ `24 tháng` |
| Giá | | Giá chưa VAT |
| VAT | | Phần trăm, ví dụ `10` |
| Giá gồm VAT | | Nếu có thì dùng thẳng, không tính lại |

Giá hiển thị trên thẻ là giá đã gồm VAT: `Giá × (1 + VAT/100)`.

Biểu tượng nhóm hàng và logo nhãn hàng quản lý ở nhãn **Nhóm hàng và biểu tượng**: chọn một trong 17 biểu tượng vẽ sẵn (mainboard, CPU, GPU, RAM, SSD, nguồn, laptop, desktop tower, SFF, màn hình, bàn phím, chuột, tai nghe, máy in, thiết bị mạng, UPS, máy chủ) hoặc tải logo riêng. Nhóm chưa đặt gì sẽ tự nhận biểu tượng theo tên. Thẻ giá ưu tiên biểu tượng của nhóm, không có thì dùng logo nhãn hàng.

### Nhãn Bảng giá

- Bảng sản phẩm sửa trực tiếp, sắp xếp theo cột, tìm kiếm, ẩn/hiện cột, thêm cột tự đặt (ví dụ "Khuyến mãi", "Giá cũ"), xuất CSV.
- **Lấy thông tin từ link:** điền "Link sản phẩm" là ứng dụng tự lấy tên, mã, nhãn hàng, nhóm, bảo hành và giá.
- **Mẫu thẻ giá riêng:** cột "Mẫu thẻ giá" chọn mẫu cho từng sản phẩm, ưu tiên hơn mẫu của ô.
- **Lấy giá từ web:** mỗi dòng có "Link sản phẩm" và "Tự lấy giá". Ứng dụng đọc giá từ dữ liệu sản phẩm của trang (JSON-LD, thẻ meta); trang không có thì điền "Chữ gợi ý" là đoạn chữ ngay trước giá. Chu kỳ kiểm tra chỉnh được (tối thiểu 15 phút). Tuỳ chọn tự gửi thẻ giá lên màn khi giá đổi.
- **Gửi thẻ giá đã đổi:** gửi lại các máy có thẻ giá khác lần gửi trước.

### Khoá hiển thị

Nút **Khoá hiển thị ô này** trong từng ô: thiết bị chỉ hiện ô đó (các màn khác tắt khỏi vòng xoay), lịch tự cập nhật vẫn chạy nhưng không chuyển sang ô khác. **Bỏ khoá** trả thời lượng về như trước khi khoá. **Gửi ngay** luôn chuyển sang ô vừa gửi; nếu thiết bị rớt kết nối lúc vẽ lại, ứng dụng kết nối lại để chuyển.

### Nhãn Ảnh cá nhân

- Tải nhiều ảnh cùng lúc (kéo thả, nhận cả HEIC của iPhone), hoặc "Tạo trang chữ" nền trắng/đen/đỏ.
- Chỉnh ảnh: lấp đầy hoặc vừa khung, phóng to và chọn vùng, xoay, lật, sáng, tương phản, độ nét, đen/trắng/đỏ hoặc đen/trắng, khuếch tán, viền khung.
- Chèn nhiều dòng chữ: phông có đủ dấu tiếng Việt, cỡ, đậm, nghiêng, gạch chân, in hoa, màu chữ, viền chữ, nền chữ, căn lề, vị trí (bấm lên ảnh xem trước để đặt), độ rộng khung, giãn dòng, các kiểu dựng sẵn.
- Xem trước đúng như màn eink sẽ hiện; chỉnh sửa tự lưu, ảnh gốc giữ nguyên.
- "Gửi ngay" một ảnh lên một ô, hoặc lập **Bộ ảnh xoay vòng** cho một ô: đổi ảnh mỗi 1–24 giờ, lần lượt hoặc ngẫu nhiên.

### Mẫu thẻ giá cho màn 2.13 inch

Nhãn Thiết kế thẻ giá chia mẫu theo khổ màn. Bốn mẫu dựng sẵn cho màn 2.13 inch (250×122): Gọn, Giá lớn, Khuyến mãi, Có mã QR (mã QR gần hết chiều cao thẻ để quét được). Trường "Dành cho màn" quyết định khổ xem trước. Trên màn nhỏ chữ phụ tối thiểu 11 điểm, tên dài tự cắt kèm dấu ….

### Màn EPD-nRF5 (NRF_EPD_xxxx, ví dụ nhãn giá 2.13 inch)

Quét tìm thiết bị nhận cả màn chạy firmware mã nguồn mở EPD-nRF5. Màn này chỉ có một màn hình (không có ô nhớ, đặt giờ hay xoay vòng): nội dung của ô được vẽ thẳng lên màn. "Kiểm tra" đọc cấu hình (mã màn, kích thước gói); phần "Hiệu chỉnh" chỉnh xoay ảnh, đảo lớp đỏ, lệch ngang và có "Vẽ ảnh thử" để dò hướng. Ứng dụng chỉ dùng các lệnh khởi tạo, ghi ảnh và vẽ lại; không đổi chân nối, cấu hình hay firmware.

### Nhãn Thiết kế thẻ giá

Mẫu thẻ giá chỉnh được: dải tiêu đề, biểu tượng nhóm, cỡ chữ, dòng phụ, ô nổi bật, giá cũ gạch ngang, kiểu và màu giá, đơn vị tiền, ghi chú VAT, dòng chân thẻ, mã QR link sản phẩm, viền. Xem trước ngay với sản phẩm thật và cỡ màn 4,2" hoặc 2,13". Có 4 mẫu dựng sẵn; mỗi ô "Bảng giá sản phẩm" chọn một mẫu.
## Dùng với Claude (MCP)

Bật ứng dụng trước, rồi khai báo máy chủ MCP như `mcp.example.json` (sửa đường dẫn cho đúng máy). Các công cụ chính: `list_devices`, `scan_devices`, `add_device`, `update_device`, `set_slot_content`, `send_slot`, `show_screen`, `sync_time`, `set_screen_durations`, `import_price_list`, `set_group_logo`, `set_group_icon`, `get_price_list`.

## Cấu trúc

| Đường dẫn | Nội dung |
|---|---|
| `eink/protocol.py` | Khung lệnh và định dạng bố cục màn hình |
| `eink/ble.py` | Kết nối và gửi dữ liệu qua BLE (bleak) |
| `eink/render.py` | Chuyển ảnh sang 3 màu |
| `eink/sources.py` | Các nguồn nội dung |
| `eink/prices.py` | Nhập và lưu bảng giá, logo |
| `eink/icons.py` | Bộ biểu tượng nhóm hàng vẽ sẵn |
| `eink/design.py` | Mẫu thiết kế thẻ giá và cách vẽ thẻ |
| `eink/webprice.py` | Lấy giá sản phẩm từ link web theo lịch |
| `eink/claude_usage.py` | Đọc mức dùng Claude Code |
| `eink/server.py` | Máy chủ web, lịch cập nhật |
| `eink/mcp_server.py` | Máy chủ MCP |
| `web/` | Giao diện |
| `PROTOCOL.md` | Mô tả giao thức BLE |
| `DEVICE.md` | Thông tin chi tiết thiết bị: phần cứng, quảng bá, bảng GATT |
| `data/` | Dữ liệu riêng của máy (thiết bị, ảnh, bảng giá); không đưa vào git |

## Lưu ý

- Gửi một ô mất khoảng 20 giây và ghi đè nội dung cũ của ô đó. Thiết bị có thể rớt kết nối trong lúc vẽ lại màn hình.
- Chu kỳ tự cập nhật tối thiểu 10 phút.
- Ứng dụng không hỗ trợ cập nhật firmware hay khôi phục cài đặt gốc.
- Giao thức được tìm hiểu để dùng với thiết bị của chính mình; dự án không liên quan tới nhà sản xuất.

## Giấy phép

MIT, xem [LICENSE](LICENSE).
