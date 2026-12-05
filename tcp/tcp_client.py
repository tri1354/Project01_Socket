import socket


# Server configuration
HOST = "127.0.0.1"
PORT = 5000


def receive_response(sock):
    """Receive one newline-terminated echo response."""

    response = bytearray()

    while b"\n" not in response:
        data = sock.recv(4096)

        if not data:
            raise ConnectionError("Server disconnected.")

        response.extend(data)

    return bytes(response)


def start_client():
    """Connect to the TCP Echo Server."""

    # Create a TCP socket
    client_socket = socket.socket(
        socket.AF_INET,
        socket.SOCK_STREAM
    )

    try:
        print("=" * 45)
        print("       TCP ECHO CLIENT")
        print("=" * 45)

        # Connect to the server
        print(f"[*] Connecting to {HOST}:{PORT}...")

        client_socket.connect((HOST, PORT))

        print("[*] Connected successfully!")
        print("[*] Enter a message to send.")
        print("[*] Type /quit to exit.")

        while True:
            message = input("\n> ")

            if message.strip() == "/quit":
                break

            if not message:
                continue

            # Encode the message into bytes
            data = (message + "\n").encode("utf-8")

            # Send data to the server
            client_socket.sendall(data)

            # Receive the echoed response
            response = receive_response(client_socket)

            # Display the response
            print(
                f"[Server Echo] "
                f"{response.decode('utf-8').rstrip()}"
            )

    except ConnectionRefusedError:
        print("[!] Cannot connect to server.")
        print("[!] Make sure the TCP server is running.")

    except (ConnectionError, OSError) as error:
        print(f"[!] Communication error: {error}")

    except KeyboardInterrupt:
        print("\n[*] Client interrupted.")

    finally:
        client_socket.close()
        print("[*] Client socket closed.")


if __name__ == "__main__":
    start_client()