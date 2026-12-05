import socket


# Server configuration
HOST = "0.0.0.0"
PORT = 5000
BUFFER_SIZE = 4096


def handle_client(conn, addr):
    """Receive data from a client and echo it back."""

    print(f"[*] Connected by {addr[0]}:{addr[1]}")

    with conn:
        while True:
            # Receive data from the client
            data = conn.recv(BUFFER_SIZE)

            # An empty byte string means the client disconnected
            if not data:
                print("[*] Client disconnected.")
                break

            # Display received message
            message = data.decode("utf-8", errors="replace")

            print(f"[Client] {message.rstrip()}")

            # Send the same data back to the client
            conn.sendall(data)

            print("[*] Echo response sent.")


def start_server():
    """Create and start the TCP Echo Server."""

    # Create a TCP socket
    server_socket = socket.socket(
        socket.AF_INET,
        socket.SOCK_STREAM
    )

    # Allow the port to be reused after restarting the server
    server_socket.setsockopt(
        socket.SOL_SOCKET,
        socket.SO_REUSEADDR,
        1
    )

    try:
        # Bind the socket to IP and port
        server_socket.bind((HOST, PORT))

        # Start listening for incoming connections
        server_socket.listen()

        print("=" * 45)
        print("       TCP ECHO SERVER")
        print("=" * 45)
        print(f"[*] Listening on {HOST}:{PORT}")
        print("[*] Waiting for client connections...")
        print("[*] Press Ctrl+C to stop the server.")

        while True:
            # Accept a client connection
            conn, addr = server_socket.accept()

            # Handle this client
            handle_client(conn, addr)

    except KeyboardInterrupt:
        print("\n[*] Server is shutting down.")

    except OSError as error:
        print(f"[!] Server error: {error}")

    finally:
        server_socket.close()
        print("[*] Server socket closed.")


if __name__ == "__main__":
    start_server()