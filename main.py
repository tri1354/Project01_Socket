"""
LAN Chat & File Sharing - chương trình chính.

    python main.py --name Quan
    python main.py --name Alice --port 5001 --bcast 127.255.255.255   (test trên 1 máy)

main.py nối 3 phần lại với nhau:
  - PeerDiscovery (udp/)  : biết ai đang online
  - ChatNode (tcp/)       : chat và gửi file
  - Console (ui/)         : in ra màn hình mà không làm vỡ dòng đang gõ
và giữ trạng thái chat: đang chat với ai, lịch sử, số tin chưa đọc.
"""

import argparse
import threading

from tcp.chat_node import ChatNode
from udp.peer_discovery import PeerDiscovery
from ui.console import Console


class LANChatApplication:
    def __init__(self, name, tcp_port, broadcast_address, downloads_dir):
        # Tên của mình
        self.name = name
        # TCP port mình lắng nghe
        self.tcp_port = tcp_port
        # Màn hình: mọi lệnh in đều đi qua đây
        self.console = Console()
        # Phần UDP: báo sự kiện bằng cách gọi self.show
        self.discovery = PeerDiscovery(name, tcp_port, broadcast_address, on_event=self.show)
        # Phần TCP: truyền các hàm callback để ChatNode báo ngược về đây
        self.chat_node = ChatNode(name, tcp_port, downloads_dir,
                                  on_message=self.on_message, on_event=self.show,
                                  on_connected=self.on_connected,
                                  on_disconnected=self.on_disconnected,
                                  on_progress=self.on_progress)
        # Khóa bảo vệ 3 biến trạng thái bên dưới (main thread và các thread nhận cùng dùng)
        self.state_lock = threading.RLock()
        # Đang chat với ai: (ip, port) hoặc None
        self.current_peer = None
        # Lịch sử chat: (ip, port) -> danh sách dòng "[Tên] nội dung"
        self.histories = {}
        # Tin chưa đọc: (ip, port) -> danh sách dòng chưa hiện
        self.unread = {}
        # Mốc phần trăm đã in (chỉ dùng khi không có terminal thật)
        self.progress_steps = {}

    def show(self, text):
        """In một dòng qua console (an toàn với nhiều thread)."""
        self.console.print(text)

    # ------------------------------------------------------------
    # Callback từ ChatNode (chạy trong thread nền)
    # ------------------------------------------------------------

    def on_connected(self, peer_key, peer_name, outgoing):
        """Có kết nối chat mới."""
        # Chuỗi "ip:port" để in
        where = f"{peer_key[0]}:{peer_key[1]}"
        # Mình chủ động /chat -> start_chat sẽ in thông báo, ở đây chỉ báo đã nối
        if outgoing:
            self.show(f"[*] Connected to {peer_name} ({where})")
            return
        # Người khác mở chat với mình
        with self.state_lock:
            # Mình chưa chat với ai -> người này thành partner hiện tại
            if self.current_peer is None:
                self.current_peer = peer_key
                self.show(f"[*] {peer_name} ({where}) started a chat with you. "
                          f"Now chatting with {peer_name}.")
            # Mình đang chat với người khác -> chỉ báo
            else:
                self.show(f"[*] {peer_name} ({where}) connected. "
                          f"Type /chat {peer_name} to switch.")

    def on_message(self, peer_key, peer_name, text):
        """Có tin nhắn đến."""
        # Dòng hiển thị
        line = f"[{peer_name}] {text}"
        # Đọc/ghi trạng thái dưới khóa
        with self.state_lock:
            # Lưu vào lịch sử của peer này
            self.histories.setdefault(peer_key, []).append(line)
            # Đúng người đang chat -> in ngay
            if peer_key == self.current_peer:
                self.show(line)
                return
            # Người khác -> cất vào hàng chưa đọc
            self.unread.setdefault(peer_key, []).append(line)
            # Báo có tin mới kèm số tin chưa đọc
            self.show(f"[*] New message from {peer_name} ({len(self.unread[peer_key])} unread)")

    def on_disconnected(self, peer_key, peer_name, reason):
        """Kết nối chat bị đóng (peer /leave, tắt máy, mất mạng...)."""
        with self.state_lock:
            # Đó là partner hiện tại -> quay về dấu nhắc chính
            if peer_key == self.current_peer:
                self.current_peer = None
                self.show(f"[*] {peer_name} {reason}. Back to the main prompt (/list, /chat).")
            # Người khác -> chỉ báo
            else:
                self.show(f"[*] {peer_name} {reason}.")

    def on_progress(self, transfer_id, label, done, total):
        """Tiến độ gửi/nhận file. label = None nghĩa là đã xong."""
        # Xong -> xóa trạng thái trước dấu nhắc
        if label is None:
            self.console.clear_status(transfer_id)
            return
        # Tính phần trăm (file rỗng coi như 100%)
        percent = done * 100 // total if total else 100
        # Terminal thật -> hiện trước dấu nhắc, cập nhật tại chỗ
        if self.console.interactive:
            self.console.set_status(transfer_id, f"{label} {percent}%")
        # Không có terminal -> in mỗi khi qua mốc 25%
        elif percent // 25 > self.progress_steps.get(transfer_id, -1):
            self.progress_steps[transfer_id] = percent // 25
            self.show(f"[*] {label} ... {percent}%")

    # ------------------------------------------------------------
    # /list
    # ------------------------------------------------------------

    def sorted_peers(self):
        """Danh sách peer online, sắp theo tên (để số thứ tự ổn định)."""
        return sorted(self.discovery.get_peers(), key=lambda p: (p["name"].lower(), p["ip"], p["tcp_port"]))

    def show_peers(self):
        # Danh sách peer và các kết nối đang mở
        peers, connections = self.sorted_peers(), self.chat_node.get_connections()
        # Dòng tiêu đề
        lines = ["========== ONLINE USERS =========="]
        # Không có ai
        if not peers:
            lines.append("No other users are online.")
        # Đọc trạng thái dưới khóa
        with self.state_lock:
            # Mỗi peer một dòng, đánh số từ 1
            for number, peer in enumerate(peers, start=1):
                # Khóa nhận diện peer
                key = (peer["ip"], peer["tcp_port"])
                # Ghi chú thêm: đang chat / đã kết nối / số tin chưa đọc
                notes = []
                if key == self.current_peer:
                    notes.append("current chat")
                elif key in connections:
                    notes.append("connected")
                if self.unread.get(key):
                    notes.append(f"{len(self.unread[key])} unread")
                # Ghép dòng
                line = f"{number}. {peer['name']} ({peer['ip']}) TCP:{peer['tcp_port']} {peer['status']}"
                lines.append(line + (f"  [{', '.join(notes)}]" if notes else ""))
        # Dòng kết
        lines.append("==================================")
        # In cả khối một lần (không bị tin nhắn khác chen giữa)
        self.show("\n".join(lines))

    # ------------------------------------------------------------
    # /chat, /leave, gửi tin, /send
    # ------------------------------------------------------------

    def find_peer(self, target):
        """Tìm peer theo số thứ tự trong /list hoặc theo tên."""
        # Danh sách hiện tại
        peers = self.sorted_peers()
        # Là số -> lấy theo số thứ tự
        if target.isdigit():
            if 1 <= int(target) <= len(peers):
                return peers[int(target) - 1]
            self.show("[!] Invalid peer number. Type /list to see numbers.")
            return None
        # Tìm theo tên (không phân biệt hoa thường) trong danh sách online
        for peer in peers:
            if peer["name"].lower() == target.lower():
                return peer
        # Không thấy -> tìm trong các kết nối đang mở (peer có thể vừa hết hạn UDP)
        for (ip, port), info in self.chat_node.get_connections().items():
            if info["name"].lower() == target.lower():
                return {"name": info["name"], "ip": ip, "tcp_port": port}
        # Không tìm thấy
        self.show(f"[!] Peer '{target}' not found. Type /list.")
        return None

    def start_chat(self, target):
        """/chat <tên|số>: mở kết nối hoặc chuyển sang chat với peer đó."""
        # Tìm peer
        peer = self.find_peer(target)
        if peer is None:
            return
        # Khóa nhận diện
        key = (peer["ip"], peer["tcp_port"])
        # Đang chat với chính người này rồi
        if key == self.current_peer:
            self.show(f"[*] You are already chatting with {peer['name']}.")
            return
        # Mở kết nối TCP (hoặc dùng lại kết nối có sẵn); lỗi thì ChatNode đã báo
        if not self.chat_node.connect_to_peer(peer):
            return
        # Đổi partner và lấy các tin chưa đọc
        with self.state_lock:
            self.current_peer = key
            unread = self.unread.pop(key, [])
            # Có tin chưa đọc -> in ra hết
            if unread:
                self.show(f"[*] Switched to {peer['name']} - {len(unread)} unread:\n" + "\n".join(unread))
            # Không có
            else:
                self.show(f"[*] Now chatting with {peer['name']}.")

    def current_connection(self):
        """Trả về partner hiện tại nếu kết nối còn sống, ngược lại None."""
        with self.state_lock:
            # Kết nối đã mất -> xóa partner
            if self.current_peer not in self.chat_node.get_connections():
                self.current_peer = None
            return self.current_peer

    def leave_chat(self):
        """/leave: gửi BYE và đóng kết nối với partner hiện tại."""
        # Partner hiện tại
        key = self.current_connection()
        # Không chat với ai
        if key is None:
            self.show("[!] You are not in a chat.")
            return
        # Bỏ partner rồi đóng kết nối
        with self.state_lock:
            self.current_peer = None
        self.chat_node.leave_chat(key)

    def send_text(self, text):
        """Dòng chữ thường: gửi cho partner hiện tại."""
        # Partner hiện tại
        key = self.current_connection()
        # Chưa chat với ai
        if key is None:
            self.show("[!] No active chat. Use /chat <name|number>.")
            return
        # Gửi được -> lưu lịch sử và hiện tin của mình
        if self.chat_node.send_chat_message(key, text):
            with self.state_lock:
                line = f"[{self.name}] {text}"
                self.histories.setdefault(key, []).append(line)
                self.show(line)

    def send_file(self, path):
        """/send <file>: gửi file cho partner hiện tại (chạy nền)."""
        # Partner hiện tại
        key = self.current_connection()
        # Chưa chat với ai
        if key is None:
            self.show("[!] No active chat. Use /chat <name|number> first.")
            return
        # Bỏ dấu nháy nếu đường dẫn được kéo-thả vào terminal: "C:\a b\x.pdf"
        path = path.strip().strip('"').strip("'")
        # ChatNode mở thread gửi riêng, lệnh trả về ngay
        self.chat_node.send_file(key, path)

    # ------------------------------------------------------------
    # Xử lý lệnh
    # ------------------------------------------------------------

    def show_help(self):
        self.show("========== COMMANDS ==========\n"
                  "/list                  Show online users\n"
                  "/chat <name|number>    Open / switch chat\n"
                  "<any text>             Send a message to current partner\n"
                  "/send <file>           Send a file to current partner\n"
                  "/leave                 Close the current chat\n"
                  "/status <online|away>  Change your status\n"
                  "/help                  Show commands\n"
                  "/quit                  Exit application\n"
                  "==============================")

    def handle_command(self, line):
        # Dòng trống -> bỏ qua
        if not line.strip():
            return
        # Không bắt đầu bằng "/" -> là tin nhắn
        if not line.startswith("/"):
            self.send_text(line)
            return
        # In lại lệnh phía trên dòng nhập, giống một shell
        self.show(f"> {line}")
        # Tách lệnh và tham số: "/chat Minh" -> "/chat", "Minh"
        command, _, argument = line.strip().partition(" ")
        command, argument = command.lower(), argument.strip()
        # /list
        if command == "/list":
            self.show_peers()
        # /status <online|away>
        elif command == "/status":
            self.discovery.change_status(argument.lower())
        # /chat <tên|số>
        elif command == "/chat" and argument:
            self.start_chat(argument)
        # /send <file>
        elif command == "/send" and argument:
            self.send_file(argument)
        # /leave
        elif command == "/leave":
            self.leave_chat()
        # /help
        elif command == "/help":
            self.show_help()
        # /quit -> ném SystemExit để thoát vòng lặp chính
        elif command == "/quit":
            raise SystemExit
        # Thiếu tham số hoặc lệnh lạ
        else:
            self.show(f"[!] Invalid command: {line.strip()}. Type /help.")

    # ------------------------------------------------------------
    # Khởi động và vòng lặp chính
    # ------------------------------------------------------------

    def start(self):
        # Lời chào
        self.show("=" * 45 + "\n       LAN CHAT APPLICATION\n" + "=" * 45)
        self.show(f"[*] Your name: {self.name}")
        # Mở TCP server TRƯỚC: không quảng bá một port chưa nghe được
        try:
            self.chat_node.start_server()
        # Port đã bị chiếm
        except OSError as error:
            self.show(f"[!] Cannot listen on TCP port {self.tcp_port}: {error}\n"
                      f"    Is another instance using it? Try --port {self.tcp_port + 1}")
            return
        # Bật UDP discovery; lỗi thì đóng TCP rồi thoát
        if not self.discovery.start():
            self.chat_node.close()
            return
        # In hướng dẫn và bật chế độ đọc từng phím
        self.show_help()
        self.console.start()
        # Vòng lặp chính (main thread): đọc lệnh -> xử lý
        try:
            while True:
                # Chờ người dùng gõ một dòng
                line = self.console.read_line()
                # None = Ctrl+C / Ctrl+D / hết input
                if line is None:
                    break
                # Xử lý dòng vừa gõ
                self.handle_command(line)
        # Ctrl+C (Linux) hoặc /quit
        except (KeyboardInterrupt, SystemExit):
            pass
        # Luôn dọn dẹp: trả terminal, đóng TCP, dừng UDP
        finally:
            self.console.stop()
            print("[*] Shutting down application.", flush=True)
            self.chat_node.close()
            self.discovery.stop()
            print("[*] Application stopped.", flush=True)


if __name__ == "__main__":
    # Khai báo tham số dòng lệnh
    parser = argparse.ArgumentParser(description="LAN Chat & File Sharing")
    parser.add_argument("--name", required=True, help="Your display name")
    parser.add_argument("--port", type=int, default=5000, help="TCP listening port (default 5000)")
    parser.add_argument("--bcast", default="255.255.255.255",
                        help="Broadcast address (127.255.255.255 to test on one machine)")
    parser.add_argument("--downloads", default="downloads", help="Folder for received files")
    # Đọc tham số
    args = parser.parse_args()
    # Port phải hợp lệ
    if not 1 <= args.port <= 65535:
        parser.error("--port must be between 1 and 65535")
    # Tên không được rỗng và không chứa "|" (dấu phân cách của giao thức)
    if "|" in args.name or not args.name.strip():
        parser.error("Name must be non-empty and cannot contain '|'")
    # Tạo và chạy ứng dụng
    LANChatApplication(args.name.strip(), args.port, args.bcast, args.downloads).start()
