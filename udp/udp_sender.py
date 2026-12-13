"""
Milestone 1 - UDP sender: mỗi dòng gõ vào được gửi thành một datagram.
Chạy: python udp/udp_sender.py   (sau khi đã chạy udp/udp_receiver.py)
UDP không có connect/accept: chỉ cần socket() -> sendto().
"""

import socket

# Địa chỉ bên nhận
HOST = "127.0.0.1"
# Cổng bên nhận
PORT = 9999


def start_sender():
    # Socket UDP (SOCK_DGRAM) dùng IPv4
    sender_socket = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    # Bắt lỗi và Ctrl+C
    try:
        # Thông báo
        print(f"[*] UDP sender -> {HOST}:{PORT}. Type /quit to exit.")
        # Vòng lặp nhập
        while True:
            # Đọc một dòng
            message = input("> ")
            # Thoát
            if message.strip() == "/quit":
                break
            # Bỏ qua dòng trống
            if not message:
                continue
            # Gửi một datagram (không bắt tay, không biết bên kia có nhận được không)
            sender_socket.sendto(message.encode("utf-8"), (HOST, PORT))
            # Thông báo đã gửi
            print("[*] Datagram sent.")
    # Lỗi socket
    except OSError as error:
        print(f"[!] UDP error: {error}")
    # Ctrl+C
    except KeyboardInterrupt:
        print("\n[*] UDP sender interrupted.")
    # Luôn đóng socket
    finally:
        sender_socket.close()
        print("[*] UDP socket closed.")


# Chỉ chạy khi gọi trực tiếp file này
if __name__ == "__main__":
    start_sender()
