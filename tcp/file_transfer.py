"""
Gửi file trên một kết nối TCP RIÊNG (mỗi file một kết nối).

Kết nối chat và kết nối file khác socket, khác thread,
nên gửi file lớn không làm nghẽn chat.

    Bên gửi                                  Bên nhận
    connect()  ---- bắt tay 3 bước ------->  accept()
    FILE|Quan|5000|slides.pdf|2516582\\n -->  đọc header, mở file .part
    <2516582 byte dữ liệu>              -->  recv() lặp, ghi xuống đĩa
                                        <--  OK\\n  (hoặc ERR|lý do\\n)
    close()                                  đổi tên .part -> tên thật

Lỗi giữa chừng: bên nhận XÓA file .part, bên gửi báo lỗi.
"""

import os
import socket

from tcp.protocol import recv_line, send_line

# Đọc/gửi file theo từng khối 64 KB
CHUNK_SIZE = 64 * 1024
# Chờ connect() tối đa 5 giây
CONNECT_TIMEOUT = 5
# 30 giây không có dữ liệu -> coi như kết nối chết
IO_TIMEOUT = 30


class TransferError(Exception):
    """Lỗi riêng của việc truyền file (ví dụ bên kia trả ERR)."""


def format_size(size):
    """Đổi số byte sang dạng dễ đọc: 2516582 -> '2.4 MB'."""
    # Dưới 1 KB: in số byte
    if size < 1024:
        return f"{size} B"
    # Dưới 1 MB: in KB
    if size < 1024 * 1024:
        return f"{size / 1024:.1f} KB"
    # Dưới 1 GB: in MB
    if size < 1024 ** 3:
        return f"{size / 1024 ** 2:.1f} MB"
    # Còn lại: in GB
    return f"{size / 1024 ** 3:.1f} GB"


def safe_filename(name):
    """Không tin tên file từ mạng: '../../Windows/evil.exe' -> 'evil.exe'."""
    # Đổi \ thành / rồi chỉ giữ phần sau dấu / cuối cùng (bỏ mọi thư mục)
    name = name.replace("\\", "/").split("/")[-1]
    # Thay ký tự Windows không cho phép và ký tự điều khiển bằng "_"
    name = "".join("_" if c in '<>:"|?*' or ord(c) < 32 else c for c in name)
    # Windows không cho tên kết thúc bằng dấu cách hoặc dấu chấm
    name = name.strip().rstrip(".")
    # Tên rỗng / "." / ".." -> dùng tên mặc định
    if name in ("", ".", ".."):
        name = "received_file"
    # Trả về tên an toàn
    return name


def open_unique_part_file(folder, filename):
    """Chọn tên chưa dùng ('a.txt', 'a (1).txt', ...) và tạo file '<tên>.part'."""
    # Tách tên và đuôi: "a.txt" -> ("a", ".txt")
    stem, ext = os.path.splitext(filename)
    # Số thứ tự thêm vào tên khi bị trùng
    counter = 0
    # Thử lần lượt cho tới khi được tên trống
    while True:
        # Lần đầu dùng tên gốc, các lần sau thêm " (1)", " (2)"...
        candidate = filename if counter == 0 else f"{stem} ({counter}){ext}"
        # Đường dẫn file hoàn chỉnh trong thư mục downloads
        final_path = os.path.join(folder, candidate)
        # File tạm trong lúc đang nhận
        part_path = final_path + ".part"
        # Chỉ dùng tên này nếu chưa có file thật trùng tên
        if not os.path.exists(final_path):
            # Mode "xb" = tạo mới, báo lỗi nếu đã tồn tại (2 lượt nhận không giành nhau)
            try:
                return open(part_path, "xb"), part_path, final_path
            # Đã có lượt nhận khác dùng tên này -> thử tên kế
            except FileExistsError:
                pass
        # Tăng số thứ tự
        counter += 1


def send_file(peer_ip, peer_port, my_name, my_port, path, on_progress=None, on_socket=None):
    """Chạy trong thread "file sender". Gửi 1 file, chờ bên nhận trả OK."""
    # Kích thước file (byte)
    size = os.path.getsize(path)
    # Chỉ gửi tên file, không gửi đường dẫn thư mục của máy mình
    filename = safe_filename(os.path.basename(path))
    # Mở kết nối TCP MỚI tới peer (bắt tay 3 bước diễn ra ở đây)
    sock = socket.create_connection((peer_ip, peer_port), timeout=CONNECT_TIMEOUT)
    # try/finally: chắc chắn đóng socket dù thành công hay lỗi
    try:
        # Cho ChatNode biết socket để có thể đóng khi người dùng /quit
        if on_socket:
            on_socket(sock)
        # Mỗi lần send/recv chờ tối đa IO_TIMEOUT giây
        sock.settimeout(IO_TIMEOUT)
        # Gửi header: ai gửi, tên file, bao nhiêu byte
        send_line(sock, f"FILE|{my_name}|{my_port}|{filename}|{size}")
        # Số byte đã gửi
        sent = 0
        # Mở file ở chế độ đọc nhị phân
        with open(path, "rb") as file:
            # Gửi cho tới khi đủ size byte
            while sent < size:
                # Đọc một khối (không vượt quá phần còn lại)
                chunk = file.read(min(CHUNK_SIZE, size - sent))
                # File bị ngắn đi trong lúc gửi
                if not chunk:
                    raise TransferError("File became shorter while sending.")
                # Gửi khối này
                sock.sendall(chunk)
                # Cập nhật số byte đã gửi
                sent += len(chunk)
                # Báo tiến độ để hiện phần trăm
                if on_progress:
                    on_progress(sent, size)
        # Chờ bên nhận xác nhận đã ghi đủ xuống đĩa
        reply = recv_line(sock)
        # Không phải OK -> bên nhận báo lỗi (ERR|lý do)
        if reply != "OK":
            raise TransferError(f"Receiver refused: {reply.partition('|')[2] or reply}")
    # Bên nhận đóng kết nối trước khi trả lời
    except ConnectionError as error:
        raise TransferError(f"Connection lost: {error}")
    # Luôn đóng socket
    finally:
        sock.close()


def parse_file_header(parts):
    """parts = dòng FILE đã tách theo '|'. Trả về (tên_người_gửi, port, tên_file, size)."""
    # Phải có ít nhất 5 trường và bắt đầu bằng FILE
    if len(parts) < 5 or parts[0] != "FILE":
        raise ValueError("Invalid FILE header.")
    # Trường 1: tên người gửi
    sender_name = parts[1]
    # Trường 2: TCP port của người gửi
    sender_port = int(parts[2])
    # Trường cuối: số byte
    size = int(parts[-1])
    # Ở giữa là tên file (ghép lại phòng khi tên file có dấu |)
    filename = "|".join(parts[3:-1])
    # Kiểm tra giá trị hợp lệ
    if not sender_name or not 1 <= sender_port <= 65535 or size < 0:
        raise ValueError("Invalid FILE header.")
    # Trả về 4 giá trị
    return sender_name, sender_port, filename, size


def receive_file(sock, filename, size, downloads_dir, on_progress=None):
    """Chạy trong thread "TCP receiver". Nhận đúng `size` byte, trả về đường dẫn file."""
    # Tạo thư mục downloads nếu chưa có
    os.makedirs(downloads_dir, exist_ok=True)
    # Chọn tên không trùng và mở file .part
    file, part_path, final_path = open_unique_part_file(downloads_dir, safe_filename(filename))
    # 30 giây không nhận được gì -> báo lỗi timeout
    sock.settimeout(IO_TIMEOUT)
    # Bắt mọi lỗi để còn xóa file dở
    try:
        # Số byte đã nhận
        received = 0
        # "with" tự đóng file (Windows không xóa được file đang mở)
        with file:
            # Nhận cho tới khi đủ size byte
            while received < size:
                # Chỉ đọc phần còn thiếu
                chunk = sock.recv(min(CHUNK_SIZE, size - received))
                # Bên gửi ngắt kết nối giữa chừng
                if not chunk:
                    raise TransferError(f"Sender disconnected at {received}/{size} bytes.")
                # Ghi khối xuống đĩa
                file.write(chunk)
                # Cập nhật số byte đã nhận
                received += len(chunk)
                # Báo tiến độ
                if on_progress:
                    on_progress(received, size)
        # Nhận đủ: đổi "slides.pdf.part" thành "slides.pdf"
        os.replace(part_path, final_path)
    # Có lỗi (mạng, timeout, đĩa đầy...)
    except (OSError, TransferError) as error:
        # Xóa file nhận dở
        if os.path.exists(part_path):
            os.remove(part_path)
        # Cố báo lỗi cho bên gửi (có thể không gửi được nếu mạng đã đứt)
        try:
            send_line(sock, f"ERR|{error}")
        except OSError:
            pass
        # Đổi lỗi timeout thành câu dễ hiểu
        if isinstance(error, socket.timeout):
            raise TransferError("Transfer timed out.")
        # Ném lỗi lên cho ChatNode in thông báo
        raise
    # Thành công: báo OK cho bên gửi (lỗi ở bước này không ảnh hưởng file đã lưu)
    try:
        send_line(sock, "OK")
    except OSError:
        pass
    # Trả về nơi đã lưu file
    return final_path
