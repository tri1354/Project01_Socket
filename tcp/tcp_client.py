"""
Milestone 1 - TCP echo client: gửi một dòng, nhận lại đúng dòng đó từ server.
Chạy: python tcp/tcp_client.py   (sau khi đã chạy tcp/tcp_server.py)
Thứ tự gọi của client TCP: socket() -> connect() -> sendall()/recv() -> close()
"""

import socket

# Địa chỉ server (127.0.0.1 = chính máy này)
HOST = "127.0.0.1"
# Cổng của server
PORT = 5000


def receive_response(sock):
    """Nhận cho tới khi gặp '\\n' (một recv() có thể chưa đủ cả dòng)."""
    # Bộ đệm
    response = bytearray()
    # Lặp tới khi có ký tự xuống dòng
    while b"\n" not in response:
        # Nhận thêm dữ liệu
        data = sock.recv(4096)
        # Server đóng kết nối
        if not data:
            raise ConnectionError("Server disconnected.")
        # Nối vào bộ đệm
        response.extend(data)
    # Trả về cả dòng
    return bytes(response)


def start_client():
    """Kết nối tới server rồi gửi/nhận theo từng dòng."""
    # Socket TCP dùng IPv4
    client_socket = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    # Bắt lỗi và Ctrl+C
    try:
        # Kết nối tới server (bắt tay 3 bước)
        client_socket.connect((HOST, PORT))
        # Thông báo
        print(f"[*] Connected to {HOST}:{PORT}. Type /quit to exit.")
        # Vòng lặp nhập
        while True:
            # Đọc một dòng từ bàn phím
            message = input("> ")
            # Thoát
            if message.strip() == "/quit":
                break
            # Bỏ qua dòng trống
            if not message:
                continue
            # Thêm "\n" để server biết đâu là hết dòng, rồi đổi sang byte
            client_socket.sendall((message + "\n").encode("utf-8"))
            # Chờ server gửi trả
            response = receive_response(client_socket)
            # In kết quả
            print(f"[Server Echo] {response.decode('utf-8').rstrip()}")
    # Server chưa chạy
    except ConnectionRefusedError:
        print("[!] Cannot connect to server. Make sure tcp_server.py is running.")
    # Lỗi mạng khác
    except OSError as error:
        print(f"[!] Communication error: {error}")
    # Ctrl+C
    except KeyboardInterrupt:
        print("\n[*] Client interrupted.")
    # Luôn đóng socket
    finally:
        client_socket.close()
        print("[*] Client socket closed.")


# Chỉ chạy khi gọi trực tiếp file này
if __name__ == "__main__":
    start_client()
