"""
Application-layer protocol over TCP.

Every TCP connection starts with ONE header line (ends with "\\n") that
says what the connection is for:

    Chat connection:  HELLO|<name>|<tcp_port>\\n
    File connection:  FILE|<name>|<tcp_port>|<filename>|<size_in_bytes>\\n
                      <exactly size_in_bytes raw bytes>
                      receiver answers: OK\\n   or   ERR|<reason>\\n

After HELLO, the chat connection carries frames (TCP is a byte stream,
so every frame has a header telling the receiver how much to read):

    MSG|<byte_length>|<UTF-8 text>
    BYE|
"""

BUFFER_SIZE = 4096

MAX_HEADER_LINE = 1024          # bytes, for HELLO / FILE / OK lines
MAX_MESSAGE_BYTES = 64 * 1024   # one chat message (one line of text)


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


def recv_until(sock, delimiter=b"|", limit=64):
    """
    Receive bytes until the delimiter is found (delimiter not included).
    Reads 1 byte at a time so we never consume bytes of the next field.
    """

    data = bytearray()

    while True:
        chunk = sock.recv(1)

        if not chunk:
            raise ConnectionError("Connection closed unexpectedly.")

        if chunk == delimiter:
            return bytes(data)

        data.extend(chunk)

        if len(data) > limit:
            raise ValueError("Protocol header is too long.")


def recv_line(sock):
    """Receive one header line ending with '\\n' and decode it."""

    raw = recv_until(sock, b"\n", MAX_HEADER_LINE)

    try:
        return raw.decode("utf-8").rstrip("\r")
    except UnicodeDecodeError as error:
        raise ValueError("Header is not valid UTF-8.") from error


def send_line(sock, line):
    sock.sendall((line + "\n").encode("utf-8"))


def send_message(sock, message, send_lock):
    """
    Send a MSG frame.

    Format:
        MSG|<byte_length>|<UTF-8 bytes>
    """

    payload = message.encode("utf-8")

    if len(payload) > MAX_MESSAGE_BYTES:
        raise ValueError(
            f"Message is too long (max {MAX_MESSAGE_BYTES} bytes)."
        )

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

        if not 0 <= message_length <= MAX_MESSAGE_BYTES:
            raise ValueError(f"Invalid message length: {message_length}")

        payload = recv_exact(sock, message_length)

        try:
            return "MSG", payload.decode("utf-8")
        except UnicodeDecodeError as error:
            raise ValueError("Message is not valid UTF-8.") from error

    if message_type == b"BYE":
        return "BYE", None

    raise ValueError(f"Unknown message type: {message_type!r}")
