# Giao thức BLE của EINK-V113-42000 (app Eink Clock, com.ledeink.app v39)

Rút ra bằng cách dịch ngược app Android (Flutter, blutter). "Đã thử" = đã gửi thật tới thiết bị ngày 2026-12-14.

## GATT

- Chip Renesas DA14585, màn 4.2 inch 400×300 đen/trắng/đỏ.
- Service `afdbecdd-1234-abcd-2007-aabbccddeeff` (app cũng chấp nhận `afdb0001-1234-abcd-2007-aabbccddeeff`).
- Characteristic `772ae377-b3d2-4f8e-4042-5481d121199c` (Read, Write, Indicate): vừa ghi lệnh vừa nhận phản hồi.
- Ghi có phản hồi (write with response). MTU đo được 135, nên gói 128 byte gửi được.
- Lệnh gửi ở dạng thô, không mã hoá.

## Khung lệnh

`20 07 <lệnh> [dữ liệu] AF`

| Lệnh | Ý nghĩa | Khung | Trạng thái |
|---|---|---|---|
| 01 | Tải bố cục vào ô | `20 07 01 <ô-1> <dàiLo> <dàiHi> AF`, chờ ít nhất 500 ms, rồi gửi dữ liệu thô theo gói 128 byte, cách 8 ms | đã thử: ảnh toàn màn 2 màu (30.039 byte) hiển thị đúng; chờ 300 ms thì màn hình trắng |
| 02 | Đặt giờ | `20 07 02 giờ phút giây ngày tháng năm%100 AF` | đã thử, ghi thành công |
| 03 | Hiệu chỉnh giờ | `20 07 03 kiểu n AF` (kiểu 0 không / 1 +1 phút / 2 −1 phút; n 0..126) | chưa thử |
| 04 | Giờ ngủ | `20 07 04 bđGiờ bđPhút ktGiờ ktPhút chếĐộ AF` (0 màn ngủ / 1 Slot 1 / 2 Slot 2) | chưa thử |
| 05 | Đếm lùi / đếm tiến ngày | `20 07 05 lùiHi lùiLo tiếnHi tiếnLo AF` | chưa thử |
| 06 | Đảo màu | `20 07 06 AF` | chưa thử |
| 07 | Thời lượng 10 màn hình | `20 07 07 t0..t9 AF` (phút 0..250, 0 = tắt; 0–4 mặt mặc định, 5–9 Slot 1–5) | đã thử: thiết bị lưu và trả đúng giá trị mới trong gói trạng thái ở lần kết nối sau |
| 08 | Hiện màn hình ngay | `20 07 08 chỉSố AF` (0..9) | đã thử, hoạt động; khi thiết bị đang vẽ lại màn hình (khoảng 15–20 giây) kết nối có thể rớt |
| 09 | Đồng bộ giờ khi kết nối | như lệnh 02; thiết bị trả gói trạng thái | đã thử, có phản hồi |
| 0A | Chỉ đường | `20 07 0A mLo mHi biểuTượng giờ phút N <utf8×N> AF` | chưa thử |
| 0C | Chu kỳ làm mới toàn màn | `20 07 0C phút AF` | chưa thử |
| 0D | Thông báo tiền về | `20 07 0D dài <utf8> AF` | chưa thử |
| 0E | Báo thức | `20 07 0E giờ phút chếĐộ AF` | chưa thử |
| 0F | Thoát chỉ đường | `20 07 0F AF` | chưa thử |
| 11 | App gửi sau mỗi gói trạng thái | `20 07 11 AF` | đã thử, không có phản hồi |
| 1C | KHÔI PHỤC CÀI ĐẶT GỐC (xoá hết) | `20 07 1C AF` | không thử |

App tự giới hạn 5 giây giữa hai lệnh cài đặt.

## Gói trạng thái (30 byte, trả về sau lệnh 09)

| Byte | Nội dung |
|---|---|
| 0–5 | Địa chỉ MAC |
| 6–7, 8–9 | Giờ:phút bắt đầu và kết thúc ngủ |
| 10 | Chế độ màn ngủ |
| 11, 12 | Kiểu hiệu chỉnh giờ, chu kỳ |
| 13–22 | Thời lượng 10 màn hình |
| 23–24, 25–26 | Đếm lùi, đếm tiến (big-endian) |
| 27 | Chu kỳ làm mới (phút) |
| 28–29 | Giờ:phút báo thức |

## Bố cục màn hình (dữ liệu của lệnh 01)

Số 16 bit đều little-endian.

```
45 49 4E 4B          "EINK"
02                   phiên bản định dạng (firmware > 100)
<rộng i16> <cao i16> 400, 300
<xoayDọc u8>         0 hoặc 1
<sốĐốiTượng u8>
rồi mỗi đối tượng:   <loại u8> <độDàiThân u16> <thân>
```

| Loại | Đối tượng | Thân |
|---|---|---|
| 1 | Đồng hồ số | x, y (i16), font u8, cỡ i16, màu u8 |
| 2 | Văn bản | x, y, font u8, đậm u8, đảoMàu u8, màu u8, chuỗi (độ dài i16 + UTF-8) |
| 3 | Hình học | x, y, kiểu u8, tuỳChỉnh i16, cỡ i16, nétDày u8, màu u8 |
| 4 | Ảnh | x, y, rộng, cao (i16), màu u8, độDàiDữLiệu i16, dữ liệu |
| 5 | Lịch | x, y, kiểuLịch i8, màu u8 |
| 6 | Siêu văn bản | x, y, màu u8, đệm u8, độDài i16, dữ liệu glyph |

Ảnh: 1 bit mỗi điểm, không nén. Điểm thứ `i = y*rộng + x` nằm ở `byte[i>>3]`, bit `i & 7` (bit thấp trước), 1 = có mực. Màu 1 = đen, 2 = đỏ. Ảnh hai màu là hai đối tượng ảnh chồng nhau. Giới hạn tổng của app cho màn 4.2 inch là 81.920 byte, nhưng độ dài trong khung chỉ có 16 bit nên phải dưới 65.536.
