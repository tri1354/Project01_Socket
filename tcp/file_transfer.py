"""
File transfer over its own TCP connection (one connection per file).

Using a separate connection means a big file never blocks the chat
connection: chat frames and file bytes travel on different sockets,
handled by different threads.

    Sender                                   Receiver
    ------                                   --------
    connect() ---------- 3-way handshake ---> accept()
    FILE|Quan|5000|slides.pdf|2516582\\n --->  parse header, open .part file
    <2516582 raw bytes>                 --->  recv() in a loop, write to disk
                                        <---  OK\\n   (or ERR|reason\\n)
    close()                                   rename .part -> final name

If anything goes wrong (connection lost, timeout, disk full), the receiver
deletes the partial .part file and the sender reports an error.
"""

import os
import shutil
import socket

from tcp.protocol import recv_line, send_line


CHUNK_SIZE = 64 * 1024
CONNECT_TIMEOUT = 5      # seconds
IO_TIMEOUT = 30          # seconds without any progress -> give up

WINDOWS_RESERVED = {
    "CON", "PRN", "AUX", "NUL",
    *(f"COM{i}" for i in range(1, 10)),
    *(f"LPT{i}" for i in range(1, 10)),
}


class TransferError(Exception):
    pass


def format_size(size):
    for unit in ("B", "KB", "MB", "GB"):
        if size < 1024 or unit == "GB":
            if unit == "B":
                return f"{size} B"
            return f"{size:.1f} {unit}"
        size /= 1024
    return f"{size:.1f} GB"


# --------------------------------------------------
# Safe file names
# --------------------------------------------------

def safe_filename(name):
    """
    Never trust a file name received from the network.
    "../../Windows/evil.exe" must become "evil.exe" inside downloads/.
    """

    # Keep only the last path component (handles / and \)
    name = name.replace("\\", "/").split("/")[-1]

    # Replace characters that are invalid on Windows and control chars
    name = "".join(
        "_" if (c in '<>:"|?*' or ord(c) < 32) else c
        for c in name
    )

    # Windows does not allow trailing spaces or dots
    name = name.strip().rstrip(".")

    if not name or name in (".", ".."):
        name = "received_file"

    stem, ext = os.path.splitext(name)

    if stem.upper() in WINDOWS_RESERVED:
        stem = "_" + stem

    # Keep the name reasonably short
    if len(stem) > 150:
        stem = stem[:150]

    return stem + ext[:30]


def open_unique_part_file(folder, filename):
    """
    Pick a free name in `folder` ("a.txt", "a (1).txt", ...) and create
    "<name>.part" exclusively, so two transfers never use the same file.
    Returns (file_object, part_path, final_path).
    """

    stem, ext = os.path.splitext(filename)
    counter = 0

    while True:
        candidate = filename if counter == 0 else f"{stem} ({counter}){ext}"
        final_path = os.path.join(folder, candidate)
        part_path = final_path + ".part"

        if not os.path.exists(final_path):
            try:
                file = open(part_path, "xb")      # x = fail if exists
                return file, part_path, final_path
            except FileExistsError:
                pass

        counter += 1


def remove_quietly(path):
    try:
        os.remove(path)
    except OSError:
        pass


# --------------------------------------------------
# Sender side (runs in its own "file sender" thread)
# --------------------------------------------------

def send_file(peer_ip, peer_port, my_name, my_port, path,
              on_progress=None, on_socket=None):
    """
    Send one file. Blocks until the receiver confirms with OK.
    on_progress(sent_bytes, total_bytes) is called after every chunk.
    on_socket(sock) lets the caller close the socket on shutdown.
    Raises OSError / TransferError on failure.
    """

    size = os.path.getsize(path)
    filename = safe_filename(os.path.basename(path))

    sock = socket.create_connection(
        (peer_ip, peer_port),
        timeout=CONNECT_TIMEOUT
    )

    try:
        if on_socket:
            on_socket(sock)

        sock.settimeout(IO_TIMEOUT)

        send_line(sock, f"FILE|{my_name}|{my_port}|{filename}|{size}")

        sent = 0

        with open(path, "rb") as file:
            while sent < size:
                chunk = file.read(min(CHUNK_SIZE, size - sent))

                if not chunk:
                    raise TransferError(
                        "File became shorter while sending."
                    )

                sock.sendall(chunk)
                sent += len(chunk)

                if on_progress:
                    on_progress(sent, size)

        if size == 0 and on_progress:
            on_progress(0, 0)

        # Wait until the receiver has saved the whole file
        reply = recv_line(sock)

        if reply != "OK":
            reason = reply.split("|", 1)[1] if "|" in reply else reply
            raise TransferError(f"Receiver refused: {reason}")

        return filename, size

    except ConnectionError as error:
        raise TransferError(f"Connection lost: {error}") from error

    finally:
        try:
            sock.close()
        except OSError:
            pass


# --------------------------------------------------
# Receiver side (runs in the connection's receiver thread)
# --------------------------------------------------

def parse_file_header(parts):
    """parts = header line split by '|'. Returns (name, port, filename, size)."""

    if len(parts) < 5 or parts[0] != "FILE":
        raise ValueError("Invalid FILE header.")

    sender_name = parts[1]
    sender_port = int(parts[2])
    size = int(parts[-1])
    filename = "|".join(parts[3:-1])     # tolerate '|' inside the name

    if not sender_name or not 1 <= sender_port <= 65535 or size < 0:
        raise ValueError("Invalid FILE header.")

    return sender_name, sender_port, filename, size


def receive_file(sock, filename, size, downloads_dir,
                 on_progress=None):
    """
    Receive exactly `size` bytes into downloads_dir.
    Returns the final path. On any error the partial file is deleted,
    ERR is sent back (if possible) and the error is re-raised.
    """

    os.makedirs(downloads_dir, exist_ok=True)

    free = shutil.disk_usage(downloads_dir).free

    if size > free:
        try:
            send_line(sock, "ERR|Not enough disk space")
        except OSError:
            pass
        raise TransferError(
            f"Not enough disk space for {format_size(size)}."
        )

    file, part_path, final_path = open_unique_part_file(
        downloads_dir,
        safe_filename(filename)
    )

    sock.settimeout(IO_TIMEOUT)

    try:
        received = 0

        with file:
            while received < size:
                chunk = sock.recv(min(CHUNK_SIZE, size - received))

                if not chunk:
                    raise TransferError(
                        f"Sender disconnected at "
                        f"{received}/{size} bytes."
                    )

                file.write(chunk)
                received += len(chunk)

                if on_progress:
                    on_progress(received, size)

        os.replace(part_path, final_path)

    except (OSError, TransferError) as error:
        remove_quietly(part_path)

        try:
            send_line(sock, f"ERR|{error}")
        except OSError:
            pass

        if isinstance(error, socket.timeout):
            raise TransferError("Transfer timed out.") from error

        raise

    # The file is complete on disk: confirm to the sender.
    try:
        send_line(sock, "OK")
    except OSError:
        pass

    return final_path
