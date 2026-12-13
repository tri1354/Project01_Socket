# Ôn tập: viết lại từng tính năng trong khoảng 10–15 dòng

Khi vấn đáp, giảng viên có thể yêu cầu viết lại một tính năng tại chỗ. Mỗi mục dưới đây là **phần lõi**
của một tính năng, đã bỏ xử lý lỗi và phần hiển thị. Hãy luyện viết lại không nhìn tài liệu, rồi so với
code thật trong repo (đường dẫn ghi ở đầu mỗi mục).

Mẹo khi viết lại: nói to **thứ tự gọi hàm socket** trước khi viết, rồi viết vòng lặp, cuối cùng mới thêm điều kiện thoát.

| Socket | Phía chủ động | Phía bị động |
|---|---|---|
| TCP | `socket()` → `connect()` → `sendall()`/`recv()` → `close()` | `socket()` → `bind()` → `listen()` → `accept()` → `recv()`/`sendall()` |
| UDP | `socket()` → `sendto()` | `socket()` → `bind()` → `recvfrom()` |

---

## 1. TCP server: mỗi kết nối một thread (`tcp/chat_node.py`: `start_server`, `accept_connections`)

```python
import socket, threading

def handle(conn, addr):                      # chạy trong thread riêng cho mỗi client
    while True:
        data = conn.recv(4096)               # chờ dữ liệu
        if not data:                         # b"" = client đã đóng kết nối
            break
        print(addr, data.decode())
    conn.close()

server = socket.socket(socket.AF_INET, socket.SOCK_STREAM)    # TCP, IPv4
server.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)  # chạy lại ngay được
server.bind(("0.0.0.0", 5000))               # mọi IP của máy, cổng 5000
server.listen()
while True:
    conn, addr = server.accept()             # chờ kết nối mới (sau bắt tay 3 bước)
    threading.Thread(target=handle, args=(conn, addr), daemon=True).start()
```

Câu hỏi hay gặp: *Vì sao cần thread?* `accept()` và `recv()` đều chặn. Không có thread thì khi đang
chờ tin của A, chương trình không nhận được kết nối của B.

## 2. TCP client: kết nối và giới thiệu (`ChatNode.connect_to_peer`)

```python
import socket

sock = socket.create_connection(("192.168.1.12", 5000), timeout=5)  # = socket() + connect()
sock.sendall(b"HELLO|Quan|5000\n")         # dòng đầu: cho bên kia biết tên + port của mình
sock.settimeout(None)                      # chat: chờ tin bao lâu cũng được
sock.sendall(b"MSG|5|hello")               # gửi một frame tin nhắn
sock.close()
```

*Vì sao phải gửi port trong HELLO?* Source port của kết nối là port tạm do hệ điều hành chọn,
không phải port mà peer đang lắng nghe.

## 3. UDP broadcast mỗi 3 giây (`PeerDiscovery.broadcast_presence`)

```python
import socket, time

sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)          # UDP
sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)       # nhiều instance chung cổng 9999
sock.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)       # cho phép gửi broadcast
sock.bind(("", 9999))
while True:
    msg = "HELLO|Quan|5000|online"
    sock.sendto(msg.encode(), ("255.255.255.255", 9999))         # một datagram tới mọi máy
    time.sleep(3)
```

Trong code thật, `time.sleep(3)` được thay bằng `broadcast_wakeup.wait(3)` để `/status` có thể gửi ngay.

## 4. UDP listener + danh sách online + timeout 10 giây (`listen_for_peers`, `remove_inactive_peers`)

```python
peers, lock = {}, threading.Lock()

def listener():
    while True:
        data, (ip, _) = sock.recvfrom(1024)                       # ip lấy từ gói tin
        _, name, port, status = data.decode().split("|")
        with lock:                                                # nhiều thread cùng dùng peers
            peers[(ip, int(port))] = {"name": name, "status": status, "last": time.monotonic()}

def cleanup():
    while True:
        time.sleep(0.5)
        with lock:
            for key, p in list(peers.items()):                    # list(): được xóa khi đang duyệt
                if time.monotonic() - p["last"] > 10:
                    del peers[key]; print(p["name"], "is now offline")
```

*Mất một gói HELLO thì sao?* Không sao: 3 giây sau có gói mới, phải mất liền khoảng 3 gói (10 giây) mới bị coi là offline.

## 5. `recv_exact`: nhận đủ n byte (`tcp/protocol.py`)

```python
def recv_exact(sock, size):
    data = bytearray()
    while len(data) < size:                          # một recv() có thể trả về ít hơn
        chunk = sock.recv(min(4096, size - len(data)))  # chỉ xin phần còn thiếu
        if not chunk:                                # bên kia đóng kết nối giữa chừng
            raise ConnectionError("closed")
        data.extend(chunk)
    return bytes(data)
```

*Vì sao không gọi `recv(size)` một lần?* TCP là byte stream. `recv(100)` có thể trả về 30 byte, phần còn lại tới sau.

## 6. Framing: gửi và nhận MSG (`send_message`, `receive_frame`)

```python
def send_msg(sock, text, lock):
    payload = text.encode("utf-8")                   # độ dài tính bằng BYTE ("chào" = 5 byte)
    with lock:                                       # 2 thread không gửi xen lẫn nhau
        sock.sendall(f"MSG|{len(payload)}|".encode() + payload)

def recv_until(sock, stop=b"|"):
    data = b""
    while (c := sock.recv(1)) != stop:               # đọc từng byte tới dấu |
        if not c: raise ConnectionError("closed")
        data += c
    return data

def recv_msg(sock):
    kind = recv_until(sock)                          # b"MSG" hoặc b"BYE"
    if kind == b"BYE": return None
    length = int(recv_until(sock))                   # độ dài
    return recv_exact(sock, length).decode("utf-8")  # đúng length byte
```

## 7. Gửi file có phần trăm (`tcp/file_transfer.py`: `send_file`)

```python
def send_file(ip, port, path):
    size = os.path.getsize(path)
    sock = socket.create_connection((ip, port))      # kết nối TCP RIÊNG cho file
    sock.sendall(f"FILE|Quan|5000|{os.path.basename(path)}|{size}\n".encode())
    sent = 0
    with open(path, "rb") as f:
        while chunk := f.read(65536):                # đọc từng khối 64 KB
            sock.sendall(chunk)
            sent += len(chunk)
            print(f"\r{sent * 100 // size}%", end="")  # tiến độ
    reply = sock.recv(16)                            # chờ bên nhận trả OK
    sock.close()
    return reply == b"OK\n"
```

Gọi trong thread riêng để vẫn chat được: `threading.Thread(target=send_file, args=(ip, port, path), daemon=True).start()`.

## 8. Nhận file, lỗi thì xóa file dở (`receive_file`)

```python
def receive_file(sock, filename, size):
    name = filename.replace("\\", "/").split("/")[-1]   # chặn "../../x": chỉ giữ tên cuối
    part = os.path.join("downloads", name + ".part")
    try:
        with open(part, "wb") as f:
            received = 0
            while received < size:
                chunk = sock.recv(min(65536, size - received))
                if not chunk: raise ConnectionError("sender disconnected")
                f.write(chunk); received += len(chunk)
        os.replace(part, os.path.join("downloads", name))  # đủ rồi mới đổi tên
        sock.sendall(b"OK\n")
    except OSError:
        os.remove(part)                               # lỗi: xóa file dở
        raise
```

## 9. Gõ phím khi tin nhắn đến (`ui/console.py`)

```python
buffer, lock = "", threading.Lock()

def show_message(line):                       # gọi từ thread nhận tin
    with lock:                                # chỉ một thread in tại một thời điểm
        sys.stdout.write("\r\033[K")          # 1. về đầu dòng + xóa dòng đang gõ
        sys.stdout.write(line + "\n")         # 2. in tin nhắn
        sys.stdout.write("> " + buffer)       # 3. vẽ lại dấu nhắc + chữ đang gõ
        sys.stdout.flush()

while True:                                   # main thread (Windows)
    ch = msvcrt.getwch()                      # đọc 1 phím, không cần Enter
    with lock:
        if ch == "\r":   send(buffer); buffer = ""
        elif ch == "\b": buffer = buffer[:-1]
        else:            buffer += ch
        sys.stdout.write("\r\033[K> " + buffer); sys.stdout.flush()
```

*Vì sao không dùng `input()`?* `input()` tự quản lý dòng đang gõ, chương trình không biết người dùng
đã gõ gì nên không vẽ lại được sau khi in tin nhắn.

## 10. Tin chưa đọc và chuyển partner (`main.py`: `on_message`, `start_chat`)

```python
current, unread = None, {}                    # partner hiện tại; (ip, port) -> các dòng chưa đọc

def on_message(key, name, text):              # gọi từ thread nhận tin
    with state_lock:
        if key == current:
            show(f"[{name}] {text}")
        else:
            unread.setdefault(key, []).append(f"[{name}] {text}")
            show(f"[*] New message from {name} ({len(unread[key])} unread)")

def switch_to(key, name):                     # lệnh /chat <name>
    global current
    with state_lock:
        current = key
        for line in unread.pop(key, []):      # in hết tin chưa đọc rồi xóa
            show(line)
```

## 11. Xử lý lệnh (`main.py`: `handle_command`)

```python
def handle_command(line):
    if not line.startswith("/"):                     # chữ thường = tin nhắn
        return send_text(line)
    command, _, arg = line.partition(" ")           # "/chat Minh" -> "/chat", "Minh"
    if   command == "/list":   show_peers()
    elif command == "/chat":   start_chat(arg)
    elif command == "/send":   send_file(arg)
    elif command == "/leave":  leave_chat()
    elif command == "/status": discovery.change_status(arg)
    elif command == "/quit":   raise SystemExit
    else:                      show("[!] Unknown command. Type /help.")
```

---

## Câu hỏi lý thuyết hay gặp

| Câu hỏi | Trả lời ngắn |
|---|---|
| Vì sao discovery dùng UDP, chat dùng TCP? | Discovery lặp lại mỗi 3 s nên mất gói không sao, broadcast chỉ có ở UDP. Chat cần đủ và đúng thứ tự nên dùng TCP. |
| Vì sao cần header độ dài? | TCP không giữ ranh giới tin nhắn; hai lần `send()` có thể đến trong một lần `recv()`. |
| `SO_REUSEADDR` để làm gì? | Cho nhiều instance trên một máy cùng bind cổng UDP 9999; với TCP thì chạy lại server ngay được. |
| `SO_BROADCAST` để làm gì? | Mặc định hệ điều hành chặn gửi tới địa chỉ broadcast. |
| Lock dùng ở đâu, vì sao? | Danh sách peer, danh sách kết nối, trạng thái chat và màn hình đều được nhiều thread dùng chung; không có lock sẽ đọc/ghi dở dang hoặc in chồng lên nhau. |
| Vì sao mỗi file một kết nối TCP riêng? | File lớn không chặn tin nhắn chat; mỗi kết nối có thread riêng. |
| Ba bước bắt tay xảy ra khi nào trong code? | Trong `connect()` / `create_connection()` phía chủ động; `accept()` trả về khi đã xong. |
| Peer tắt đột ngột thì sao? | `recv()` trả về `b""` hoặc ném lỗi; thread nhận gỡ kết nối và báo "connection closed". |
| Hai người `/chat` nhau cùng lúc? | Hai kết nối được tạo; cả hai bên cùng giữ kết nối có (tên, port) người khởi tạo nhỏ hơn. |
| Truyền file bị ngắt? | Bên nhận ghi vào `.part`; lỗi thì xóa `.part`, chỉ đổi tên khi nhận đủ. |
