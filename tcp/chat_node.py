"""
Phần TCP của ứng dụng: nhận kết nối, chat, gửi/nhận file.

Các thread:
  - TCP acceptor : chờ accept() kết nối mới, mỗi kết nối mở 1 thread receiver
  - TCP receiver : mỗi kết nối 1 thread
                   kết nối chat -> nhận frame MSG/BYE
                   kết nối file -> lưu file vào downloads/
  - File sender  : mỗi lần /send 1 thread, gửi file mà không chặn chat

ChatNode không tự in ra màn hình: nó gọi các hàm callback do main.py truyền vào.
"""

import itertools
import os
import socket
import threading

from tcp.file_transfer import (TransferError, format_size, parse_file_header,
                               receive_file, send_file)
from tcp.protocol import receive_frame, recv_line, send_bye, send_line, send_message

# Chờ dòng header đầu tiên tối đa 5 giây
HANDSHAKE_TIMEOUT = 5
# Chờ connect() tối đa 5 giây
CONNECT_TIMEOUT = 5


class ChatNode:
    def __init__(self, name, tcp_port, downloads_dir="downloads", on_message=None,
                 on_event=None, on_connected=None, on_disconnected=None, on_progress=None):
        # Tên của mình
        self.name = name
        # TCP port mình lắng nghe
        self.tcp_port = tcp_port
        # Thư mục lưu file nhận được
        self.downloads_dir = downloads_dir
        # Callback: có tin nhắn đến (peer_key, tên, nội dung)
        self.on_message = on_message
        # Callback: một dòng thông báo cần in
        self.on_event = on_event
        # Callback: kết nối chat mới (peer_key, tên, mình_chủ_động?)
        self.on_connected = on_connected
        # Callback: kết nối chat bị đóng (peer_key, tên, lý do)
        self.on_disconnected = on_disconnected
        # Callback: tiến độ file (mã_lượt, nhãn, đã_xong, tổng); nhãn None = xong
        self.on_progress = on_progress
        # Các kết nối chat đang mở: key = (ip, tcp_port của peer)
        self.connections = {}
        # Khóa bảo vệ self.connections (nhiều thread cùng đọc/ghi)
        self.connections_lock = threading.Lock()
        # Các lượt truyền file đang chạy: mã_lượt -> {"socket":..., "thread":...}
        self.transfers = {}
        # Khóa bảo vệ self.transfers
        self.transfers_lock = threading.Lock()
        # Bộ đếm sinh mã lượt truyền 1, 2, 3...
        self.transfer_ids = itertools.count(1)
        # Socket lắng nghe (tạo trong start_server)
        self.server_socket = None
        # Cờ báo dừng cho mọi thread
        self.stop_event = threading.Event()

    # ------------------------------------------------------------
    # Gọi callback (nếu main.py không truyền thì in thẳng)
    # ------------------------------------------------------------

    def emit_event(self, text):
        # Có callback thì gọi, không thì print
        if self.on_event:
            self.on_event(text)
        else:
            print(text, flush=True)

    def emit_progress(self, transfer_id, label, done, total):
        # Chỉ báo khi có callback
        if self.on_progress:
            self.on_progress(transfer_id, label, done, total)

    # ------------------------------------------------------------
    # TCP server: socket() -> bind() -> listen() -> accept()
    # ------------------------------------------------------------

    def start_server(self):
        # Tạo socket TCP (SOCK_STREAM) dùng IPv4 (AF_INET)
        self.server_socket = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        # Trên Windows: không cho 2 chương trình dùng chung 1 TCP port
        if os.name == "nt":
            self.server_socket.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        # Trên Linux/macOS: cho bind lại port ngay sau khi tắt chương trình
        else:
            self.server_socket.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        # Thử bind và listen
        try:
            # Gắn socket vào mọi địa chỉ IP của máy, đúng port của mình
            self.server_socket.bind(("0.0.0.0", self.tcp_port))
            # Bắt đầu nhận kết nối
            self.server_socket.listen()
        # Port đã bị chiếm -> đóng socket rồi báo lỗi lên main.py
        except OSError:
            self.server_socket.close()
            raise
        # Chạy thread acceptor nền (daemon = tự tắt khi chương trình thoát)
        threading.Thread(target=self.accept_connections, daemon=True).start()
        # Thông báo đã lắng nghe
        self.emit_event(f"[*] Listening on TCP port {self.tcp_port}")

    def accept_connections(self):
        """Thread TCP acceptor: chờ kết nối mới."""
        # Chạy tới khi được báo dừng
        while not self.stop_event.is_set():
            # accept() chặn cho tới khi có người kết nối
            try:
                conn, address = self.server_socket.accept()
            # Socket bị đóng (khi /quit) hoặc lỗi
            except OSError:
                # Đang tắt chương trình -> thoát vòng lặp
                if self.stop_event.is_set():
                    break
                # Lỗi tạm thời -> thử tiếp
                continue
            # Mỗi kết nối mới một thread receiver riêng
            threading.Thread(target=self.handle_incoming_connection,
                             args=(conn, address), daemon=True).start()

    # ------------------------------------------------------------
    # Kết nối đến: đọc dòng đầu để biết là chat hay file
    # ------------------------------------------------------------

    def handle_incoming_connection(self, conn, address):
        """Thread TCP receiver cho một kết nối do người khác mở."""
        # IP của bên kết nối tới
        peer_ip = address[0]
        # Bắt lỗi để một kết nối hỏng không làm sập chương trình
        try:
            # Ai kết nối mà không gửi gì thì sau 5 giây sẽ bị đóng
            conn.settimeout(HANDSHAKE_TIMEOUT)
            # Đọc dòng đầu, tách các trường theo dấu |
            parts = recv_line(conn).split("|")
            # Dòng HELLO -> kết nối chat
            if parts[0] == "HELLO" and len(parts) == 3:
                # Tên và TCP port mà peer đang lắng nghe
                peer_name, peer_port = parts[1], int(parts[2])
                # Kiểm tra hợp lệ
                if not peer_name or not 1 <= peer_port <= 65535:
                    raise ValueError("Invalid peer information.")
                # Chat chờ tin bao lâu cũng được -> bỏ timeout
                conn.settimeout(None)
                # Lưu kết nối; người khởi tạo là peer
                self.register_connection(conn, peer_name, peer_ip, peer_port,
                                         initiator=(peer_name, peer_port), outgoing=False)
            # Dòng FILE -> kết nối file
            elif parts[0] == "FILE":
                self.handle_incoming_file(conn, parts)
            # Loại kết nối lạ
            else:
                raise ValueError("Unknown connection type.")
        # Lỗi: in thông báo (trừ khi đang tắt) và đóng socket
        except (OSError, ValueError) as error:
            if not self.stop_event.is_set():
                self.emit_event(f"[!] Incoming connection from {peer_ip} rejected: {error}")
            conn.close()

    # ------------------------------------------------------------
    # Lưu kết nối chat
    # ------------------------------------------------------------

    def register_connection(self, conn, peer_name, peer_ip, peer_port, initiator, outgoing):
        """
        Lưu kết nối chat và mở thread nhận tin.
        Nếu 2 người /chat nhau CÙNG LÚC sẽ có 2 kết nối giữa 1 cặp peer.
        Cả 2 bên cùng giữ kết nối có initiator (tên, port) NHỎ HƠN -> luôn khớp nhau.
        """
        # Khóa nhận diện peer
        peer_key = (peer_ip, peer_port)
        # Thông tin của kết nối này
        info = {"name": peer_name, "ip": peer_ip, "port": peer_port, "socket": conn,
                "send_lock": threading.Lock(), "initiator": initiator}
        # Đọc/ghi dictionary dưới khóa
        with self.connections_lock:
            # Kết nối cũ tới cùng peer (nếu có)
            old = self.connections.get(peer_key)
            # Kết nối cũ có initiator nhỏ hơn -> giữ cũ, bỏ mới
            keep_new = old is None or old["initiator"] >= initiator
            # Giữ mới -> ghi đè vào dictionary
            if keep_new:
                self.connections[peer_key] = info
        # Bỏ kết nối mới
        if not keep_new:
            self.close_socket(conn)
            return
        # Đóng kết nối cũ bị thay; thread của nó sẽ tự thoát im lặng
        if old:
            self.close_socket(old["socket"])
        # Thread nhận tin cho kết nối này
        threading.Thread(target=self.receive_messages, args=(peer_key, info), daemon=True).start()
        # Chỉ báo "đã kết nối" khi đây là kết nối đầu tiên với peer này
        if old is None and self.on_connected:
            self.on_connected(peer_key, peer_name, outgoing)

    # ------------------------------------------------------------
    # Chủ động kết nối (/chat)
    # ------------------------------------------------------------

    def connect_to_peer(self, peer):
        """Kết nối tới peer lấy từ danh sách UDP. Trả về True nếu thành công."""
        # Khóa nhận diện peer
        peer_key = (peer["ip"], peer["tcp_port"])
        # Đã có kết nối -> dùng lại
        with self.connections_lock:
            if peer_key in self.connections:
                return True
        # Mở kết nối TCP (bắt tay 3 bước), chờ tối đa 5 giây
        try:
            conn = socket.create_connection(peer_key, timeout=CONNECT_TIMEOUT)
            # Giới thiệu mình: HELLO|tên|port
            send_line(conn, f"HELLO|{self.name}|{self.tcp_port}")
        # Peer đã tắt / sai port / bị firewall chặn
        except OSError as error:
            self.emit_event(f"[!] Cannot connect to {peer['name']} "
                            f"({peer['ip']}:{peer['tcp_port']}): {error}")
            return False
        # Bỏ timeout cho kết nối chat
        conn.settimeout(None)
        # Lưu kết nối; người khởi tạo là mình
        self.register_connection(conn, peer["name"], peer["ip"], peer["tcp_port"],
                                 initiator=(self.name, self.tcp_port), outgoing=True)
        # Thành công
        return True

    # ------------------------------------------------------------
    # Nhận tin (mỗi kết nối chat một thread)
    # ------------------------------------------------------------

    def receive_messages(self, peer_key, info):
        """Thread TCP receiver cho kết nối chat."""
        # Lý do kết thúc mặc định
        reason = "connection closed"
        # Lặp nhận frame
        try:
            while not self.stop_event.is_set():
                # Đọc trọn một frame
                frame_type, text = receive_frame(info["socket"])
                # Tin nhắn -> chuyển cho main.py
                if frame_type == "MSG" and self.on_message:
                    self.on_message(peer_key, info["name"], text)
                # Peer rời chat
                elif frame_type == "BYE":
                    reason = "left the chat"
                    break
        # Peer đóng kết nối bình thường
        except ConnectionError:
            pass
        # Lỗi mạng hoặc frame sai
        except (OSError, ValueError) as error:
            reason = f"connection lost ({error})"
        # Dù thoát kiểu gì cũng gỡ kết nối
        finally:
            # Chỉ báo nếu chính thread này gỡ được (kết nối chưa bị thay/đóng trước)
            if self.remove_connection(peer_key, info["socket"]):
                if not self.stop_event.is_set() and self.on_disconnected:
                    self.on_disconnected(peer_key, info["name"], reason)

    # ------------------------------------------------------------
    # Gửi tin, rời chat, gỡ kết nối
    # ------------------------------------------------------------

    def send_chat_message(self, peer_key, text):
        """Gửi một tin nhắn. Trả về True nếu gửi được."""
        # Lấy thông tin kết nối
        with self.connections_lock:
            info = self.connections.get(peer_key)
        # Không còn kết nối
        if info is None:
            self.emit_event("[!] No active connection.")
            return False
        # Gửi frame MSG
        try:
            send_message(info["socket"], text, info["send_lock"])
            return True
        # Tin quá dài
        except ValueError as error:
            self.emit_event(f"[!] {error}")
            return False
        # Mất kết nối khi gửi -> gỡ và báo
        except OSError as error:
            if self.remove_connection(peer_key, info["socket"]) and self.on_disconnected:
                self.on_disconnected(peer_key, info["name"], f"cannot send message ({error})")
            return False

    def leave_chat(self, peer_key, quiet=False):
        """Gửi BYE rồi đóng kết nối (/leave)."""
        # Lấy thông tin kết nối
        with self.connections_lock:
            info = self.connections.get(peer_key)
        # Không có kết nối -> không làm gì
        if info is None:
            return
        # Báo cho peer biết mình rời đi (lỗi thì bỏ qua)
        try:
            send_bye(info["socket"], info["send_lock"])
        except OSError:
            pass
        # Gỡ và đóng socket
        self.remove_connection(peer_key, info["socket"])
        # In thông báo (trừ khi đang /quit)
        if not quiet:
            self.emit_event(f"[*] Disconnected from {info['name']}.")

    def remove_connection(self, peer_key, conn):
        """Gỡ kết nối nếu nó VẪN là kết nối đang lưu. Trả về True nếu gỡ được."""
        # Kiểm tra và xóa dưới khóa
        with self.connections_lock:
            current = self.connections.get(peer_key)
            # Đúng socket này -> xóa khỏi dictionary
            removed = current is not None and current["socket"] is conn
            if removed:
                del self.connections[peer_key]
        # Đóng socket
        self.close_socket(conn)
        # Cho người gọi biết có gỡ hay không
        return removed

    @staticmethod
    def close_socket(conn):
        """Đóng socket, bỏ qua lỗi nếu đã đóng rồi."""
        # shutdown() đánh thức thread đang chờ recv() trên socket này
        try:
            conn.shutdown(socket.SHUT_RDWR)
        except OSError:
            pass
        # Giải phóng socket
        conn.close()

    def get_connections(self):
        """Trả về BẢN SAO các kết nối (đọc an toàn từ thread khác)."""
        with self.connections_lock:
            return dict(self.connections)

    # ------------------------------------------------------------
    # Gửi file (/send)
    # ------------------------------------------------------------

    def track_transfer(self, transfer_id, sock=None):
        """Ghi nhận lượt truyền đang chạy (để /quit có thể dừng nó)."""
        with self.transfers_lock:
            # Tạo mục mới nếu chưa có
            entry = self.transfers.setdefault(transfer_id, {})
            # Lưu socket nếu có
            if sock is not None:
                entry["socket"] = sock
            # Lưu thread đang chạy lượt này
            entry["thread"] = threading.current_thread()

    def untrack_transfer(self, transfer_id):
        """Xóa lượt truyền đã xong."""
        with self.transfers_lock:
            self.transfers.pop(transfer_id, None)

    def send_file(self, peer_key, path):
        """Kiểm tra rồi mở thread "file sender". Trả về ngay, chat vẫn chạy tiếp."""
        # Lấy thông tin peer
        with self.connections_lock:
            info = self.connections.get(peer_key)
        # Chưa có kết nối chat
        if info is None:
            self.emit_event("[!] No active connection.")
            return
        # File không tồn tại
        if not os.path.isfile(path):
            self.emit_event(f"[!] File not found: {path}")
            return
        # Chạy việc gửi trong thread riêng
        threading.Thread(target=self.send_file_worker,
                         args=(next(self.transfer_ids), info, path), daemon=True).start()

    def send_file_worker(self, transfer_id, info, path):
        """Thread "file sender"."""
        # Tên file và kích thước để hiển thị
        filename, size = os.path.basename(path), os.path.getsize(path)
        # Nhãn hiện trước dấu nhắc: "-> Bob: slides.pdf"
        label = f"-> {info['name']}: {filename}"
        # Ghi nhận lượt truyền
        self.track_transfer(transfer_id)
        # Thông báo bắt đầu
        self.emit_event(f"[*] Sending {filename} ({format_size(size)}) to {info['name']} ...")
        # Gửi và bắt lỗi
        try:
            send_file(info["ip"], info["port"], self.name, self.tcp_port, path,
                      on_progress=lambda done, total: self.emit_progress(transfer_id, label, done, total),
                      on_socket=lambda sock: self.track_transfer(transfer_id, sock))
            # Bên nhận đã trả OK
            self.emit_event(f"[*] Sending {filename} ({format_size(size)}) ... 100% Done.")
        # Lỗi mạng hoặc bên nhận báo ERR
        except (OSError, TransferError) as error:
            if not self.stop_event.is_set():
                self.emit_event(f"[!] Sending {filename} to {info['name']} failed: {error}")
        # Dọn dẹp: xóa thanh tiến độ, bỏ ghi nhận
        finally:
            self.emit_progress(transfer_id, None, 0, 0)
            self.untrack_transfer(transfer_id)

    def handle_incoming_file(self, conn, parts):
        """Nhận một file trên kết nối này (đang chạy trong thread receiver)."""
        # Đọc thông tin từ header FILE
        sender, _port, filename, size = parse_file_header(parts)
        # Mã lượt và nhãn tiến độ: "<- Alice: slides.pdf"
        transfer_id, label = next(self.transfer_ids), f"<- {sender}: {filename}"
        # Ghi nhận lượt truyền (kèm socket để /quit có thể đóng)
        self.track_transfer(transfer_id, conn)
        # Thông báo bắt đầu nhận
        self.emit_event(f"[*] Receiving {filename} ({format_size(size)}) from {sender} ...")
        # Nhận và bắt lỗi
        try:
            path = receive_file(conn, filename, size, self.downloads_dir,
                                on_progress=lambda done, total: self.emit_progress(transfer_id, label, done, total))
            # Thành công: in nơi lưu file
            self.emit_event(f"[*] Received {os.path.basename(path)} from {sender} "
                            f"({format_size(size)}) -> {path}")
        # Lỗi: receive_file đã xóa file dở
        except (OSError, TransferError) as error:
            if not self.stop_event.is_set():
                self.emit_event(f"[!] Receiving {filename} from {sender} failed: "
                                f"{str(error).rstrip('.')}. Partial file deleted.")
        # Dọn dẹp
        finally:
            self.emit_progress(transfer_id, None, 0, 0)
            self.untrack_transfer(transfer_id)
            self.close_socket(conn)

    # ------------------------------------------------------------
    # Tắt (/quit)
    # ------------------------------------------------------------

    def close(self):
        """Gửi BYE cho mọi người, đóng server, dừng các lượt truyền file."""
        # Báo mọi thread dừng
        self.stop_event.set()
        # Rời mọi cuộc chat
        for peer_key in list(self.get_connections()):
            self.leave_chat(peer_key, quiet=True)
        # Đóng socket lắng nghe -> accept() thoát
        if self.server_socket:
            self.server_socket.close()
        # Lấy danh sách lượt truyền đang chạy
        with self.transfers_lock:
            transfers = list(self.transfers.values())
        # Đóng socket của chúng -> thread nhận sẽ xóa file .part
        for entry in transfers:
            if "socket" in entry:
                self.close_socket(entry["socket"])
        # Chờ các thread đó dọn xong (tối đa 2 giây mỗi thread)
        for entry in transfers:
            entry["thread"].join(timeout=2)
        # Thông báo
        self.emit_event("[*] TCP Chat stopped.")
