"""
Milestone 1 - TCP echo server: nhận dữ liệu từ client và gửi trả y nguyên.
Chạy: python tcp/tcp_server.py   (rồi chạy tcp/tcp_client.py ở terminal khác)
Thứ tự gọi của server TCP: socket() -> bind() -> listen() -> accept() -> recv()/sendall()
"""

import socket

# 0.0.0.0 = nhận kết nối trên mọi địa chỉ IP của máy
HOST = "0.0.0.0"
# Cổng TCP của server
PORT = 5000
# Mỗi lần recv() đọc tối đa 4096 byte
BUFFER_SIZE = 4096


def handle_client(conn, addr):
    """Nhận dữ liệu từ một client và gửi trả lại (echo)."""
    # addr = (ip, port) của client
    print(f"[*] Connected by {addr[0]}:{addr[1]}")
    # "with" tự đóng socket khi xong
    with conn:
        # Lặp tới khi client ngắt kết nối
        while True:
            # Chờ dữ liệu từ client
            data = conn.recv(BUFFER_SIZE)
            # b"" nghĩa là client đã đóng kết nối
            if not data:
                print("[*] Client disconnected.")
                break
            # In dữ liệu nhận được (byte -> chuỗi)
            print(f"[Client] {data.decode('utf-8', errors='replace').rstrip()}")
            # Gửi trả lại y nguyên
            conn.sendall(data)
            # Báo đã echo
            print("[*] Echo response sent.")


def start_server():
    """Tạo socket và phục vụ lần lượt từng client."""
    # Socket TCP (SOCK_STREAM) dùng IPv4 (AF_INET)
    server_socket = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    # Cho phép chạy lại server ngay mà không bị "Address already in use"
    server_socket.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    # Bắt lỗi và Ctrl+C
    try:
        # Gắn socket với địa chỉ và cổng
        server_socket.bind((HOST, PORT))
        # Bắt đầu lắng nghe kết nối
        server_socket.listen()
        # Thông báo
        print(f"[*] TCP echo server listening on {HOST}:{PORT} (Ctrl+C to stop)")
        # Phục vụ mãi mãi
        while True:
            # Chờ client kết nối (bắt tay 3 bước xong thì accept() trả về)
            conn, addr = server_socket.accept()
            # Phục vụ client này (milestone 1 chỉ phục vụ 1 client một lúc)
            handle_client(conn, addr)
    # Ctrl+C
    except KeyboardInterrupt:
        print("\n[*] Server is shutting down.")
    # Lỗi socket, ví dụ cổng đang bị dùng
    except OSError as error:
        print(f"[!] Server error: {error}")
    # Luôn đóng socket lắng nghe
    finally:
        server_socket.close()
        print("[*] Server socket closed.")


# Chỉ chạy khi gọi trực tiếp file này
if __name__ == "__main__":
    start_server()
