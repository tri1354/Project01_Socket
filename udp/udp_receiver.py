"""
Milestone 1 - UDP receiver: in ra mọi datagram nhận được.
Chạy: python udp/udp_receiver.py
UDP phía nhận: socket() -> bind() -> recvfrom() (không có listen/accept).
"""

import socket

# Nhận trên mọi địa chỉ IP của máy
HOST = "0.0.0.0"
# Cổng nhận
PORT = 9999
# Một datagram tối đa 4096 byte
BUFFER_SIZE = 4096


def start_receiver():
    # Socket UDP dùng IPv4
    receiver_socket = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    # Bắt lỗi và Ctrl+C
    try:
        # Gắn socket với địa chỉ và cổng
        receiver_socket.bind((HOST, PORT))
        # Thông báo
        print(f"[*] UDP receiver listening on {HOST}:{PORT} (Ctrl+C to stop)")
        # Nhận mãi mãi
        while True:
            # Chờ một datagram; addr = (ip, port) người gửi
            data, addr = receiver_socket.recvfrom(BUFFER_SIZE)
            # In người gửi và nội dung
            print(f"[{addr[0]}:{addr[1]}] {data.decode('utf-8', errors='replace')}")
    # Ctrl+C
    except KeyboardInterrupt:
        print("\n[*] UDP receiver is shutting down.")
    # Lỗi socket, ví dụ cổng đang bị dùng
    except OSError as error:
        print(f"[!] Receiver error: {error}")
    # Luôn đóng socket
    finally:
        receiver_socket.close()
        print("[*] UDP socket closed.")


# Chỉ chạy khi gọi trực tiếp file này
if __name__ == "__main__":
    start_receiver()
