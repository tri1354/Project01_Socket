"""
Console giữ nguyên dòng đang gõ khi có tin nhắn đến (mục 4.3 của đề, cách b).

Dòng cuối màn hình luôn là dòng nhập; mọi thứ khác được in phía trên:

    [Minh] ok, which part?            <- tin nhắn in phía trên
    [-> Minh: a.pdf 42%] > you can che   <- tiến độ + dấu nhắc + chữ đang gõ

Cách làm:
  - Main thread đọc TỪNG PHÍM và giữ chữ đã gõ trong self.buffer.
  - Thread nào muốn in thì gọi Console.print(). Hàm này giữ self.lock và:
        1. xóa dòng nhập            ("\\r" + "\\033[K")
        2. in tin nhắn + xuống dòng
        3. vẽ lại "> " + buffer      (chữ gõ dở không bị mất)
  - Khóa self.lock đảm bảo 2 thread không bao giờ in cùng lúc.

Nếu không chạy trong terminal thật (ví dụ chạy test tự động bằng pipe),
console chuyển sang đọc từng dòng bình thường.
"""

import codecs
import os
import shutil
import sys
import threading

# "\r" đưa con trỏ về đầu dòng, "\033[K" (mã ANSI) xóa tới cuối dòng
CLEAR_LINE = "\r\033[K"
# Dấu nhắc nhập lệnh
PROMPT = "> "

# Windows: thư viện msvcrt đọc 1 phím không cần Enter
if os.name == "nt":
    import msvcrt
# Linux/macOS: dùng termios/tty để tắt chế độ đọc theo dòng
else:
    import select
    import termios
    import tty


class Console:
    def __init__(self):
        # Khóa màn hình: tại một thời điểm chỉ một thread được in
        self.lock = threading.RLock()
        # Chữ người dùng đã gõ nhưng chưa bấm Enter
        self.buffer = ""
        # Các dòng trạng thái ngắn (tiến độ file): mã -> chuỗi
        self.statuses = {}
        # True nếu đang chạy trong terminal thật
        self.interactive = sys.stdin.isatty() and sys.stdout.isatty()
        # Cài đặt terminal cũ (Linux) để khôi phục khi thoát
        self.old_settings = None
        # Bộ giải mã UTF-8 từng byte (Linux), để gõ được tiếng Việt
        self.decoder = codecs.getincrementaldecoder("utf-8")("replace")

    # ------------------------------------------------------------
    # Bật / tắt chế độ đọc từng phím
    # ------------------------------------------------------------

    def start(self):
        # Không phải terminal thật -> không cần làm gì
        if not self.interactive:
            return
        # Windows: lệnh rỗng này bật hỗ trợ mã ANSI trong cửa sổ console
        if os.name == "nt":
            os.system("")
        # Linux/macOS: lưu cài đặt cũ rồi bật chế độ cbreak
        else:
            self.old_settings = termios.tcgetattr(sys.stdin.fileno())
            # cbreak: mỗi phím tới ngay, không hiện lên màn hình (mình tự vẽ)
            tty.setcbreak(sys.stdin.fileno())
        # Vẽ dấu nhắc lần đầu
        with self.lock:
            self.redraw_input()

    def stop(self):
        # Không phải terminal thật -> không cần làm gì
        if not self.interactive:
            return
        # Xóa dòng nhập; từ giờ in kiểu bình thường
        with self.lock:
            sys.stdout.write(CLEAR_LINE)
            sys.stdout.flush()
            self.interactive = False
        # Linux/macOS: trả terminal về như cũ
        if self.old_settings is not None:
            termios.tcsetattr(sys.stdin.fileno(), termios.TCSADRAIN, self.old_settings)

    # ------------------------------------------------------------
    # In ra màn hình (gọi được từ BẤT KỲ thread nào)
    # ------------------------------------------------------------

    def print(self, text):
        # Giữ khóa để không thread nào chen vào giữa
        with self.lock:
            # Không phải terminal thật -> print bình thường
            if not self.interactive:
                print(text, flush=True)
                return
            # Bước 1: xóa dòng nhập hiện tại
            sys.stdout.write(CLEAR_LINE)
            # Bước 2: in tin nhắn rồi xuống dòng
            sys.stdout.write(text + "\n")
            # Bước 3: vẽ lại dấu nhắc + chữ đang gõ
            self.redraw_input()

    def set_status(self, key, text):
        """Hiện một trạng thái ngắn trước dấu nhắc (tiến độ file)."""
        with self.lock:
            # Lưu/cập nhật trạng thái
            self.statuses[key] = text
            # Vẽ lại để thấy ngay
            if self.interactive:
                self.redraw_input()

    def clear_status(self, key):
        """Xóa trạng thái khi truyền file xong."""
        with self.lock:
            # Xóa nếu có
            self.statuses.pop(key, None)
            # Vẽ lại
            if self.interactive:
                self.redraw_input()

    def redraw_input(self):
        """Vẽ lại dòng nhập. Người gọi PHẢI đang giữ self.lock."""
        # Ghép các trạng thái: "[-> Minh: a.pdf 42%] > "
        prefix = PROMPT
        if self.statuses:
            prefix = "[" + " | ".join(self.statuses.values()) + "] " + PROMPT
        # Bề ngang terminal (mặc định 80 nếu không đọc được)
        width = shutil.get_terminal_size((80, 24)).columns
        # Số ký tự còn chỗ cho chữ đang gõ (ít nhất 10)
        room = max(10, width - len(prefix) - 1)
        # Chữ dài quá 1 dòng -> chỉ hiện phần cuối, để dòng nhập không bị xuống dòng
        visible = self.buffer if len(self.buffer) <= room else "<" + self.buffer[-(room - 1):]
        # Xóa dòng rồi vẽ: trạng thái + dấu nhắc + chữ đang gõ
        sys.stdout.write(CLEAR_LINE + prefix + visible)
        # Đẩy ra màn hình ngay
        sys.stdout.flush()

    # ------------------------------------------------------------
    # Đọc một dòng lệnh (CHỈ main thread gọi)
    # ------------------------------------------------------------

    def read_line(self):
        """Trả về dòng người dùng gõ; None nếu Ctrl+C / Ctrl+D / hết input."""
        # Không phải terminal thật: đọc cả dòng như input()
        if not self.interactive:
            line = sys.stdin.readline()
            # Chuỗi rỗng = hết input
            return line.rstrip("\r\n") if line else None
        # Terminal thật: đọc từng phím
        while True:
            # Chờ một phím (None = phím đặc biệt như mũi tên, bỏ qua)
            key = self.get_key()
            if key is None:
                continue
            # Sửa buffer dưới khóa (thread khác có thể đang vẽ lại buffer)
            with self.lock:
                # Enter: trả dòng đã gõ, làm trống buffer
                if key in ("\r", "\n"):
                    line, self.buffer = self.buffer, ""
                    self.redraw_input()
                    return line
                # Ctrl+C (Windows) hoặc Ctrl+D (Linux): thoát
                if key in ("\x03", "\x04"):
                    return None
                # Backspace: xóa ký tự cuối
                if key in ("\b", "\x7f"):
                    self.buffer = self.buffer[:-1]
                # Ký tự in được (chữ, số, dấu, tiếng Việt): thêm vào buffer
                elif key.isprintable():
                    self.buffer += key
                # Vẽ lại dòng nhập sau khi buffer thay đổi
                self.redraw_input()

    def get_key(self):
        """Đọc 1 phím, không cần Enter. Trả về None với phím đặc biệt."""
        # Windows
        if os.name == "nt":
            # getwch() trả về 1 ký tự Unicode
            ch = msvcrt.getwch()
            # Mũi tên / F1..F12 gửi 2 mã: mã đầu là \x00 hoặc \xe0
            if ch in ("\x00", "\xe0"):
                # Đọc và bỏ mã thứ hai
                msvcrt.getwch()
                return None
            return ch
        # Linux/macOS: đọc từng byte, ghép thành ký tự UTF-8
        fd = sys.stdin.fileno()
        while True:
            # Đọc 1 byte thô
            byte = os.read(fd, 1)
            # Hết input -> coi như Ctrl+D
            if not byte:
                return "\x04"
            # Bộ giải mã trả về "" khi chưa đủ byte của 1 ký tự (ví dụ chữ "ạ" có 3 byte)
            ch = self.decoder.decode(byte)
            if ch:
                break
        # Phím mũi tên gửi chuỗi ESC [ A ... -> đọc bỏ các byte còn lại
        if ch == "\x1b":
            # Còn byte đang chờ trong 20 ms thì đọc bỏ
            while select.select([fd], [], [], 0.02)[0]:
                os.read(fd, 1)
            return None
        # Ký tự bình thường
        return ch
