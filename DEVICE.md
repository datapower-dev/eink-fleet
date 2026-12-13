# Thông tin thiết bị

Thông tin dưới đây đo trực tiếp trên một thiết bị `EINK-V113-42000` ngày 2026-12-14, trừ các mục ghi rõ nguồn khác. Địa chỉ MAC của thiết bị thử không được ghi lại ở đây.

## Tổng quan

| Mục | Giá trị |
|---|---|
| Tên quảng bá | `EINK-V113-42000` (app cũng nhận tiền tố `IOT47-`) |
| Cách đọc tên | `EINK` – `V113` = firmware 1.1.3 – `42000` = màn 4.2 inch |
| Màn hình | E-ink 4.2 inch, 400 × 300 điểm, ba màu đen / trắng / đỏ |
| Vi điều khiển | Renesas (Dialog) DA14585, Bluetooth LE |
| Phiên bản SDK trong firmware | `v_6.0.22.1401` |
| App chính hãng | Eink Clock (`com.ledeink.app`, bản 39 trên Android; có bản iOS) |
| Số ô tự thiết kế | 5 (Slot 1–5), cộng các mặt đồng hồ mặc định |
| Dung lượng mỗi ô (theo app) | 81.920 byte cho màn 4.2 inch; thực tế dưới 65.536 vì độ dài trong khung lệnh là 16 bit |
| Thời gian vẽ lại toàn màn | khoảng 15–20 giây; thiết bị có thể rớt kết nối BLE trong lúc này |

Theo dự án cộng đồng [schrab/DA14585-e-ink-display](https://github.com/schrab/DA14585-e-ink-display) (chưa tự kiểm chứng): mạch dùng bộ điều khiển màn họ SSD1619/SSD1683 và flash SPI FM25Q04 512 KB.

Các dòng khác mà app hỗ trợ (chưa thử): màn 2.13 inch 212×104 và 250×122 đen/trắng, dùng định dạng bố cục không có byte màu.

## Quảng bá BLE

| Mục | Giá trị |
|---|---|
| Service UUID quảng bá | `0x180A` (Device Information), `18424398-7cbc-11e9-8f9e-2a86e4085a59` |
| Dữ liệu nhà sản xuất | Company ID `0xABCD`, 2 byte; byte đầu thay đổi giữa các lần quét (thấy `1C 03`, `1F 03`, `20 03`), chưa rõ ý nghĩa |
| Kết nối đồng thời | 1; khi đang kết nối với điện thoại thì thiết bị ngừng quảng bá |
| MTU thương lượng được | 135 (Windows 11, Intel Bluetooth) |

## Bảng GATT

| Service | Characteristic | Thuộc tính | Giá trị đọc được |
|---|---|---|---|
| `0x1800` Generic Access | `0x2A00` Device Name | Read | `EINK-V113-42000` |
| | `0x2A01` Appearance | Read | `00 00` |
| `0x1801` Generic Attribute | `0x2A05` Service Changed | Read, Indicate | `01 00 FF FF` |
| `0x180A` Device Information | `0x2A29` Manufacturer | Read | `Renesas` |
| | `0x2A24` Model Number | Read | `DA14585` |
| | `0x2A26` Firmware Revision | Read | `v_6.0.22.1401` |
| | `0x2A28` Software Revision | Read | `v_6.0.22.1401` |
| | `0x2A23` System ID | Read | `12 34 56 FF FE 9A BC DE` (giá trị mẫu của SDK) |
| | `0x2A50` PnP ID | Read | `01 D2 00 80 05 00 01` |
| `afdbecdd-1234-abcd-2007-aabbccddeeff` | `9e1547ba-c365-57b5-2947-c5e1c1e1d528` | Read, Indicate | rỗng; app không dùng |
| | `772ae377-b3d2-4f8e-4042-5481d121199c` | Read, Write, Indicate | kênh lệnh và phản hồi; đọc ra là gói dữ liệu ghi gần nhất |

App chọn characteristic theo thuộc tính (đọc + ghi) chứ không theo UUID, và cũng chấp nhận service `afdb0001-1234-abcd-2007-aabbccddeeff`.

## Hành vi quan sát được

- Sau khi kết nối, gửi lệnh đồng bộ giờ `20 07 09 …` thì thiết bị trả một gói trạng thái 30 byte qua indicate (định dạng trong [PROTOCOL.md](PROTOCOL.md)).
- Gói trạng thái của thiết bị thử: không đặt giờ ngủ, Slot 1 và Slot 2 bật 5 phút, các mặt mặc định tắt, làm mới toàn màn mỗi 5 phút.
- Tải bố cục: phải chờ ít nhất 500 ms sau khung đầu `20 07 01 …` rồi mới gửi dữ liệu. Chờ 300 ms thì thiết bị vẫn báo ghi thành công nhưng màn hình trắng.
- Ảnh toàn màn hai lớp (đen + đỏ, 30.039 byte) gửi nguyên khối được, mất khoảng 18 giây với gói 128 byte ghi có phản hồi.
- Lệnh "hiện màn hình" `20 07 08 n` hoạt động cả với ô đang tắt trong vòng xoay.
- Thiết bị dùng pin; app có chế độ ngủ theo giờ để tiết kiệm pin. Chân TX–GND có thể gắn còi cho báo thức (theo hướng dẫn trong app, chưa thử).

## Chưa xác định

- Dung lượng pin và thời lượng dùng thực tế.
- Ý nghĩa 2 byte dữ liệu nhà sản xuất trong gói quảng bá.
- Ý nghĩa lệnh `20 07 11 AF` (app gửi sau mỗi gói trạng thái; thiết bị không phản hồi).
- Số lần ghi tối đa của bộ nhớ lưu bố cục.
