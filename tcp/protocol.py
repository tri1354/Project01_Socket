import socket


BUFFER_SIZE = 4096


def recv_exact(sock, size):
    """
    Receive exactly 'size' bytes from a TCP socket.

    TCP does not guarantee that one recv() call
    returns all requested bytes.
    """

    data = bytearray()

    while len(data) < size:
        chunk = sock.recv(min(BUFFER_SIZE, size - len(data)))

        if not chunk:
            raise ConnectionError("Connection closed unexpectedly.")

        data.extend(chunk)

    return bytes(data)


def recv_until(sock, delimiter=b"|"):
    """
    Receive bytes until the delimiter is found.
    Used to read protocol header fields.
    """

    data = bytearray()

    while True:
        chunk = sock.recv(1)

        if not chunk:
            raise ConnectionError("Connection closed unexpectedly.")

        if chunk == delimiter:
            return bytes(data)

        data.extend(chunk)

        if len(data) > 64:
            raise ValueError("Protocol header is too long.")


def send_message(sock, message, send_lock):
    """
    Send a MSG frame.

    Format:
        MSG|<byte_length>|<UTF-8 bytes>
    """

    payload = message.encode("utf-8")

    header = f"MSG|{len(payload)}|".encode("ascii")

    # Prevent two threads from interleaving writes.
    with send_lock:
        sock.sendall(header + payload)


def send_bye(sock, send_lock):
    """Send a BYE frame."""

    with send_lock:
        sock.sendall(b"BYE|")


def receive_frame(sock):
    """
    Receive one complete protocol frame.

    Returns:
        ("MSG", message)
        ("BYE", None)
    """

    message_type = recv_until(sock)

    if message_type == b"MSG":
        length_data = recv_until(sock)

        try:
            message_length = int(length_data.decode("ascii"))
        except ValueError as error:
            raise ValueError("Invalid message length.") from error

        if message_length < 0:
            raise ValueError("Message length cannot be negative.")

        payload = recv_exact(sock, message_length)

        return "MSG", payload.decode("utf-8")

    if message_type == b"BYE":
        return "BYE", None

    raise ValueError(f"Unknown message type: {message_type!r}")