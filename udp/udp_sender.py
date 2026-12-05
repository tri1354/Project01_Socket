import socket

# UDP sender configuration
HOST = "127.0.0.1"
PORT = 9999

def start_sender():
    """Create and start the UDP Sender."""

    # Create a UDP socket
    sender_socket = socket.socket(
        socket.AF_INET,
        socket.SOCK_DGRAM
    )

    try:
        print("=" * 45)
        print("       UDP SENDER")
        print("=" * 45)
        print(f"[*] Target: {HOST}:{PORT}")
        print("[*] Type a message to send.")
        print("[*] Type /quit to exit.")

        while True:
            message = input("\n> ")

            if message.strip() == "/quit":
                break

            if not message:
                continue

            # Encode message into bytes
            data = message.encode("utf-8")

            # Send UDP datagram to receiver
            sender_socket.sendto(
                data,
                (HOST, PORT)
            )

            print("[*] Datagram sent successfully.")

    except OSError as error:
        print(f"[!] UDP communication error: {error}")

    except KeyboardInterrupt:
        print("\n[*] UDP Sender interrupted.")

    finally:
        sender_socket.close()
        print("[*] UDP socket closed.")

if __name__ == "__main__":
    start_sender()