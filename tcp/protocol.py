"""
Giao thức tầng ứng dụng trên TCP.

TCP là "byte stream": KHÔNG có ranh giới giữa các tin nhắn.
Gửi "hi" rồi "bye" thì bên nhận có thể nhận "hibye" trong 1 lần recv(),
hoặc "h" rồi "ibye". Vì vậy mỗi tin phải có header cho biết dài bao nhiêu.

Dòng đầu tiên của MỖI kết nối TCP (kết thúc bằng "\\n") cho biết loại kết nối:
    Kết nối chat:  HELLO|<tên>|<tcp_port>\\n
    Kết nối file:  FILE|<tên>|<tcp_port>|<tên_file>|<số_byte>\\n<dữ liệu file>

Sau dòng HELLO, kết nối chat truyền các frame:
    MSG|<số_byte>|<nội dung UTF-8>
    BYE|
"""

# Mỗi lần recv() đọc tối đa 4096 byte
BUFFER_SIZE = 4096

# Dòng header (HELLO/FILE/OK) dài tối đa 1024 byte, chống kẻ xấu gửi vô tận
MAX_HEADER_LINE = 1024

# Một tin nhắn chat dài tối đa 64 KB, chống khai báo độ dài khổng lồ
MAX_MESSAGE_BYTES = 64 * 1024


def recv_exact(sock, size):
    """Nhận ĐÚNG `size` byte. Một lần recv() có thể trả về ít hơn số byte cần."""
    # Bộ đệm chứa các mảnh đã nhận
    data = bytearray()
    # Lặp cho tới khi nhận đủ size byte
    while len(data) < size:
        # Chỉ xin phần còn thiếu (không đọc lấn sang tin nhắn sau)
        chunk = sock.recv(min(BUFFER_SIZE, size - len(data)))
        # recv() trả về b"" nghĩa là bên kia đã đóng kết nối
        if not chunk:
            raise ConnectionError("Connection closed unexpectedly.")
        # Nối mảnh vừa nhận vào bộ đệm
        data.extend(chunk)
    # Trả về đủ size byte
    return bytes(data)


def recv_until(sock, delimiter=b"|", limit=64):
    """Đọc từng byte cho tới khi gặp `delimiter` (không lấy delimiter)."""
    # Bộ đệm chứa các byte trước delimiter
    data = bytearray()
    # Lặp vô hạn, thoát khi gặp delimiter
    while True:
        # Đọc đúng 1 byte để không "ăn" mất byte của trường tiếp theo
        chunk = sock.recv(1)
        # Bên kia đóng kết nối giữa chừng
        if not chunk:
            raise ConnectionError("Connection closed unexpectedly.")
        # Gặp dấu phân cách: trả về những gì đã đọc
        if chunk == delimiter:
            return bytes(data)
        # Chưa gặp: thêm byte vào bộ đệm
        data.extend(chunk)
        # Header quá dài -> dữ liệu sai hoặc bị tấn công
        if len(data) > limit:
            raise ValueError("Protocol header is too long.")


def recv_line(sock):
    """Đọc một dòng header kết thúc bằng '\\n' và đổi sang chuỗi."""
    # Đọc tới ký tự xuống dòng, tối đa MAX_HEADER_LINE byte
    raw = recv_until(sock, b"\n", MAX_HEADER_LINE)
    # Byte -> chuỗi UTF-8; bỏ "\r" nếu bên gửi dùng "\r\n"
    try:
        return raw.decode("utf-8").rstrip("\r")
    # Không phải UTF-8 hợp lệ -> báo lỗi giao thức
    except UnicodeDecodeError:
        raise ValueError("Header is not valid UTF-8.")


def send_line(sock, line):
    """Gửi một dòng header (tự thêm '\\n')."""
    # sendall() gửi hết, kể cả khi hệ điều hành chỉ nhận một phần mỗi lần
    sock.sendall((line + "\n").encode("utf-8"))


def send_message(sock, message, send_lock):
    """Gửi frame MSG|<số_byte>|<nội dung>."""
    # Chuỗi -> byte UTF-8 ("chào" = 4 ký tự nhưng 5 byte)
    payload = message.encode("utf-8")
    # Từ chối tin quá dài
    if len(payload) > MAX_MESSAGE_BYTES:
        raise ValueError(f"Message is too long (max {MAX_MESSAGE_BYTES} bytes).")
    # Header chứa độ dài tính bằng BYTE, không phải số ký tự
    header = f"MSG|{len(payload)}|".encode("ascii")
    # Khóa: 2 thread cùng gửi trên 1 socket sẽ không bị xen lẫn byte
    with send_lock:
        # Gửi header + nội dung trong một lần
        sock.sendall(header + payload)


def send_bye(sock, send_lock):
    """Gửi frame BYE| để báo rời cuộc chat."""
    # Cũng phải khóa như send_message
    with send_lock:
        # BYE không có nội dung
        sock.sendall(b"BYE|")


def receive_frame(sock):
    """Nhận một frame hoàn chỉnh. Trả về ("MSG", nội_dung) hoặc ("BYE", None)."""
    # Đọc loại frame: phần trước dấu | đầu tiên
    frame_type = recv_until(sock)
    # Frame tin nhắn
    if frame_type == b"MSG":
        # Đọc trường độ dài: phần trước dấu | thứ hai
        length_text = recv_until(sock)
        # Đổi độ dài sang số nguyên
        try:
            length = int(length_text.decode("ascii"))
        # Độ dài không phải số
        except ValueError:
            raise ValueError("Invalid message length.")
        # Độ dài âm hoặc quá lớn -> từ chối, không cấp phát bộ nhớ
        if not 0 <= length <= MAX_MESSAGE_BYTES:
            raise ValueError(f"Invalid message length: {length}")
        # Đọc ĐÚNG length byte nội dung
        payload = recv_exact(sock, length)
        # Byte -> chuỗi rồi trả về
        try:
            return "MSG", payload.decode("utf-8")
        # Nội dung không phải UTF-8
        except UnicodeDecodeError:
            raise ValueError("Message is not valid UTF-8.")
    # Frame rời chat
    if frame_type == b"BYE":
        return "BYE", None
    # Loại frame lạ
    raise ValueError(f"Unknown message type: {frame_type!r}")
