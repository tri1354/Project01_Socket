"""
Tìm người dùng trong mạng LAN bằng UDP broadcast.

Mỗi peer gửi "HELLO|<tên>|<tcp_port>|<status>" tới cổng 9999 mỗi 3 giây.
Mọi peer cùng nghe cổng 9999, nên ai cũng biết ai đang online.
Ai im lặng quá 10 giây thì bị coi là offline.

Các thread:
  - UDP broadcaster : gửi HELLO mỗi 3 giây (hoặc ngay khi đổi status)
  - UDP listener    : nhận HELLO, cập nhật danh sách peer
  - UDP cleanup     : xóa peer im lặng quá 10 giây
"""

import socket
import threading
import time

# Cổng UDP chung của mọi peer
UDP_PORT = 9999
# Gửi HELLO mỗi 3 giây
BROADCAST_INTERVAL = 3
# Im lặng quá 10 giây = offline
PEER_TIMEOUT = 10
# Một gói HELLO rất nhỏ, 1024 byte là dư
BUFFER_SIZE = 1024
# Hai trạng thái hợp lệ
VALID_STATUSES = {"online", "away"}


class PeerDiscovery:
    def __init__(self, name, tcp_port, broadcast_address, on_event=None):
        # Tên của mình
        self.name = name
        # TCP port mình lắng nghe (gửi kèm trong HELLO để người khác kết nối tới)
        self.tcp_port = tcp_port
        # Địa chỉ broadcast, ví dụ 255.255.255.255 hoặc 127.255.255.255
        self.broadcast_address = broadcast_address
        # Callback in thông báo (main.py truyền vào)
        self.on_event = on_event
        # Danh sách peer: key = (ip, tcp_port), value = dict thông tin
        self.peers = {}
        # Khóa bảo vệ self.peers (listener ghi, cleanup xóa, main đọc)
        self.peers_lock = threading.Lock()
        # Trạng thái hiện tại của mình
        self.status = "online"
        # Khóa bảo vệ self.status
        self.status_lock = threading.Lock()
        # Cờ báo các thread dừng
        self.stop_event = threading.Event()
        # Cờ đánh thức broadcaster gửi ngay (khi /status)
        self.broadcast_wakeup = threading.Event()
        # Socket UDP (tạo trong start)
        self.udp_socket = None
        # Danh sách thread để chờ khi tắt
        self.threads = []

    def emit_event(self, text):
        # Có callback thì gọi, không thì print
        if self.on_event:
            self.on_event(text)
        else:
            print(text, flush=True)

    # ------------------------------------------------------------
    # Tạo socket UDP
    # ------------------------------------------------------------

    def create_socket(self):
        # Socket UDP (SOCK_DGRAM) dùng IPv4
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        # Cho nhiều chương trình trên cùng máy bind chung cổng 9999 (phải đặt TRƯỚC bind)
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        # macOS/Linux cần thêm SO_REUSEPORT; Windows không có -> bỏ qua
        if hasattr(socket, "SO_REUSEPORT"):
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEPORT, 1)
        # Cho phép gửi tới địa chỉ broadcast
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
        # recvfrom() chờ tối đa 0.5 giây để thread còn kiểm tra cờ dừng
        sock.settimeout(0.5)
        # "" = nghe trên mọi card mạng, cổng 9999
        sock.bind(("", UDP_PORT))
        # Lưu lại để các thread dùng
        self.udp_socket = sock

    # ------------------------------------------------------------
    # Thread UDP broadcaster
    # ------------------------------------------------------------

    def broadcast_presence(self):
        # Chạy tới khi được báo dừng
        while not self.stop_event.is_set():
            # Đọc status hiện tại dưới khóa
            with self.status_lock:
                status = self.status
            # Gói tin: HELLO|Quan|5000|online
            message = f"HELLO|{self.name}|{self.tcp_port}|{status}"
            # Gửi một datagram tới địa chỉ broadcast, cổng 9999
            try:
                self.udp_socket.sendto(message.encode("utf-8"), (self.broadcast_address, UDP_PORT))
            # Lỗi gửi (mất mạng...): in ra nếu không phải đang tắt
            except OSError as error:
                if not self.stop_event.is_set():
                    self.emit_event(f"[!] UDP broadcast error: {error}")
            # Ngủ 3 giây, NHƯNG thức dậy sớm nếu /status gọi broadcast_wakeup.set()
            self.broadcast_wakeup.wait(timeout=BROADCAST_INTERVAL)
            # Hạ cờ để lần sau lại chờ đủ 3 giây
            self.broadcast_wakeup.clear()

    # ------------------------------------------------------------
    # Thread UDP listener
    # ------------------------------------------------------------

    def parse_presence(self, data):
        """Tách gói HELLO. Trả về dict, hoặc None nếu gói sai."""
        # Gói sai thì bỏ qua, không làm sập thread
        try:
            # Byte -> chuỗi, tách theo |
            parts = data.decode("utf-8").strip().split("|")
            # Phải đúng 4 trường và bắt đầu bằng HELLO
            if len(parts) != 4 or parts[0] != "HELLO":
                return None
            # Gán tên từng trường
            _, name, tcp_port, status = parts
            # Tên rỗng hoặc status lạ -> bỏ
            if not name or status not in VALID_STATUSES:
                return None
            # Port phải là số trong khoảng hợp lệ
            tcp_port = int(tcp_port)
            if not 1 <= tcp_port <= 65535:
                return None
            # Gói hợp lệ
            return {"name": name, "tcp_port": tcp_port, "status": status}
        # Không phải UTF-8 hoặc port không phải số
        except (UnicodeDecodeError, ValueError):
            return None

    def listen_for_peers(self):
        # Chạy tới khi được báo dừng
        while not self.stop_event.is_set():
            # Chờ một gói UDP; address = (ip_người_gửi, port_người_gửi)
            try:
                data, address = self.udp_socket.recvfrom(BUFFER_SIZE)
            # Hết 0.5 giây không có gói -> quay lại kiểm tra cờ dừng
            except socket.timeout:
                continue
            # Socket bị đóng khi tắt chương trình
            except OSError:
                break
            # Phân tích gói
            peer = self.parse_presence(data)
            # Gói sai -> bỏ qua
            if peer is None:
                continue
            # Gói của chính mình (broadcast cũng tới máy mình) -> bỏ qua
            if peer["name"] == self.name and peer["tcp_port"] == self.tcp_port:
                continue
            # IP lấy từ địa chỉ nguồn của gói
            ip = address[0]
            # Khóa nhận diện: (IP, TCP port) -> nhiều instance trên 1 máy vẫn phân biệt được
            key = (ip, peer["tcp_port"])
            # Cập nhật danh sách dưới khóa
            with self.peers_lock:
                # Thông tin cũ (None nếu peer mới)
                old = self.peers.get(key)
                # Ghi thông tin mới kèm thời điểm nghe thấy
                self.peers[key] = {"name": peer["name"], "ip": ip, "tcp_port": peer["tcp_port"],
                                   "status": peer["status"], "last_seen": time.monotonic()}
            # Peer mới -> thông báo online
            if old is None:
                self.emit_event(f"[*] {peer['name']} is now online ({ip}:{peer['tcp_port']})")
            # Peer cũ đổi status -> thông báo
            elif old["status"] != peer["status"]:
                self.emit_event(f"[*] {peer['name']} changed status: {old['status']} -> {peer['status']}")

    # ------------------------------------------------------------
    # Thread UDP cleanup
    # ------------------------------------------------------------

    def remove_inactive_peers(self):
        # Kiểm tra mỗi 0.5 giây; wait() trả về True khi được báo dừng
        while not self.stop_event.wait(0.5):
            # Thời điểm hiện tại (monotonic: không bị ảnh hưởng khi đổi giờ máy)
            now = time.monotonic()
            # Tên những peer vừa bị xóa
            gone = []
            # Duyệt và xóa dưới khóa
            with self.peers_lock:
                # list(...) tạo bản sao để được xóa trong lúc duyệt
                for key, info in list(self.peers.items()):
                    # Im lặng quá 10 giây
                    if now - info["last_seen"] > PEER_TIMEOUT:
                        gone.append(info["name"])
                        del self.peers[key]
            # In thông báo NGOÀI khóa (không giữ khóa lâu)
            for name in gone:
                self.emit_event(f"[*] {name} is now offline.")

    # ------------------------------------------------------------
    # Hàm cho main.py gọi
    # ------------------------------------------------------------

    def get_peers(self):
        """Trả về BẢN SAO danh sách peer."""
        with self.peers_lock:
            return list(self.peers.values())

    def change_status(self, new_status):
        """Lệnh /status online|away."""
        # Status không hợp lệ
        if new_status not in VALID_STATUSES:
            self.emit_event("[!] Usage: /status <online|away>")
            return
        # Đổi status dưới khóa
        with self.status_lock:
            # Không đổi gì
            if self.status == new_status:
                self.emit_event(f"[*] Your status is already {new_status}.")
                return
            # Gán status mới
            self.status = new_status
        # Thông báo
        self.emit_event(f"[*] Your status is now {new_status}.")
        # Đánh thức broadcaster gửi ngay, không đợi 3 giây
        self.broadcast_wakeup.set()

    def start(self):
        """Tạo socket và chạy 3 thread. Trả về False nếu lỗi."""
        # Tạo socket UDP
        try:
            self.create_socket()
        # Ví dụ: không bind được cổng 9999
        except OSError as error:
            self.emit_event(f"[!] Cannot start UDP socket: {error}")
            return False
        # Ba thread nền
        self.threads = [threading.Thread(target=self.broadcast_presence, daemon=True),
                        threading.Thread(target=self.listen_for_peers, daemon=True),
                        threading.Thread(target=self.remove_inactive_peers, daemon=True)]
        # Chạy từng thread
        for thread in self.threads:
            thread.start()
        # Thông báo
        self.emit_event(f"[*] Broadcasting presence on UDP port {UDP_PORT}")
        return True

    def stop(self):
        """Dừng 3 thread và đóng socket."""
        # Báo dừng
        self.stop_event.set()
        # Đánh thức broadcaster đang ngủ
        self.broadcast_wakeup.set()
        # Đóng socket -> recvfrom() thoát
        if self.udp_socket is not None:
            self.udp_socket.close()
        # Chờ từng thread kết thúc (tối đa 1 giây)
        for thread in self.threads:
            thread.join(timeout=1)
        # Thông báo
        self.emit_event("[*] Peer Discovery stopped.")


# ----------------------------------------------------------------
# Chạy riêng để test milestone 2:
#   python udp/peer_discovery.py --name Alice --tcp-port 5001 --bcast 127.255.255.255
# Ứng dụng đầy đủ (main.py) chỉ import class PeerDiscovery.
# ----------------------------------------------------------------

if __name__ == "__main__":
    # Thư viện đọc tham số dòng lệnh
    import argparse
    # Khai báo các tham số
    parser = argparse.ArgumentParser(description="UDP peer discovery test")
    parser.add_argument("--name", required=True)
    parser.add_argument("--tcp-port", type=int, required=True)
    parser.add_argument("--bcast", default="255.255.255.255")
    # Đọc tham số
    args = parser.parse_args()
    # Tạo discovery
    discovery = PeerDiscovery(args.name, args.tcp_port, args.bcast)
    # Chỉ chạy tiếp nếu tạo được socket
    if discovery.start():
        # Hướng dẫn lệnh
        print("Commands: /list, /status <online|away>, /quit")
        # Vòng lặp đọc lệnh
        try:
            while True:
                # Đọc một lệnh
                command = input("> ").strip()
                # Thoát
                if command == "/quit":
                    break
                # In danh sách peer
                elif command == "/list":
                    for i, p in enumerate(discovery.get_peers(), start=1):
                        print(f"{i}. {p['name']} ({p['ip']}) TCP:{p['tcp_port']} {p['status']}")
                # Đổi status
                elif command.startswith("/status "):
                    discovery.change_status(command.split()[1].lower())
        # Ctrl+C hoặc hết input
        except (EOFError, KeyboardInterrupt):
            pass
        # Luôn dừng thread
        finally:
            discovery.stop()
