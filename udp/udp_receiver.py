import socket

# UDP receiver configuration
HOST = "0.0.0.0"
PORT = 9999
BUFFER_SIZE = 4096

def start_receiver():
    """Create and start the UDP Receiver."""

    # Create a UDP socket
    receiver_socket = socket.socket(
        socket.AF_INET,
        socket.SOCK_DGRAM
    )

    try:
        # Bind the socket to IP and port
        receiver_socket.bind((HOST, PORT))

        print("=" * 45)
        print("       UDP RECEIVER")
        print("=" * 45)
        print(f"[*] Listening on {HOST}:{PORT}")
        print("[*] Waiting for UDP datagrams...")
        print("[*] Press Ctrl+C to stop the receiver.")

        while True:
            # Receive a UDP datagram
            data, addr = receiver_socket.recvfrom(BUFFER_SIZE)

            # Decode received bytes
            message = data.decode(
                "utf-8",
                errors="replace"
            )

            # Display sender information and message
            print(f"\n[Sender] {addr[0]}:{addr[1]}")
            print(f"[Message] {message}")

    except KeyboardInterrupt:
        print("\n[*] UDP Receiver is shutting down.")

    except OSError as error:
        print(f"[!] Receiver error: {error}")

    finally:
        receiver_socket.close()
        print("[*] UDP socket closed.")

if __name__ == "__main__":
    start_receiver()