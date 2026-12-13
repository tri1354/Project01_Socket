import itertools
import os
import socket
import threading

from tcp.file_transfer import (
    TransferError,
    format_size,
    parse_file_header,
    receive_file,
    send_file,
)
from tcp.protocol import (
    receive_frame,
    recv_line,
    send_bye,
    send_line,
    send_message,
)


HANDSHAKE_TIMEOUT = 5     # seconds to receive the first header line
CONNECT_TIMEOUT = 5       # seconds for connect()


class ChatNode:
    """
    TCP side of the application.

    Threads:
      - TCP acceptor: accept() new connections, one thread per connection
      - TCP receiver (one per connection):
            chat connection -> receive MSG/BYE frames
            file connection -> save the file into downloads/
      - File sender (one per /send): send a file without blocking chat

    Callbacks (all may be called from background threads):
      on_event(text)                         -> notice to print
      on_message(peer_key, peer_name, text)  -> chat message arrived
      on_connected(peer_key, peer_name, outgoing)
      on_disconnected(peer_key, peer_name, reason)
      on_progress(transfer_id, label, done, total)  (label None = finished)
    """

    def __init__(self, name, tcp_port, downloads_dir="downloads",
                 on_message=None, on_event=None, on_connected=None,
                 on_disconnected=None, on_progress=None):
        self.name = name
        self.tcp_port = tcp_port
        self.downloads_dir = downloads_dir

        self.on_message = on_message
        self.on_event = on_event
        self.on_connected = on_connected
        self.on_disconnected = on_disconnected
        self.on_progress = on_progress

        # Active chat connections:
        # key = (peer_ip, peer_tcp_port)
        self.connections = {}
        self.connections_lock = threading.Lock()

        # Active file transfers: id -> {"socket": ..., "thread": ...}
        self.transfers = {}
        self.transfers_lock = threading.Lock()
        self.transfer_ids = itertools.count(1)

        self.server_socket = None
        self.stop_event = threading.Event()

        self.accept_thread = None

    # --------------------------------------------------
    # Callback helpers
    # --------------------------------------------------

    def emit_event(self, message):
        if self.on_event:
            self.on_event(message)
        else:
            print(message, flush=True)

    def emit_message(self, peer_key, peer_name, message):
        if self.on_message:
            self.on_message(peer_key, peer_name, message)
        else:
            print(f"[{peer_name}] {message}", flush=True)

    def emit_progress(self, transfer_id, label, done, total):
        if self.on_progress:
            self.on_progress(transfer_id, label, done, total)

    # --------------------------------------------------
    # TCP Server
    # --------------------------------------------------

    def start_server(self):
        """Create TCP listening socket and start acceptor thread."""

        self.server_socket = socket.socket(
            socket.AF_INET,
            socket.SOCK_STREAM
        )

        # Windows: SO_REUSEADDR lets two programs bind the SAME TCP port,
        # which would hide a "port already in use" mistake. Use the
        # exclusive option there instead.
        if os.name == "nt" and hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
            self.server_socket.setsockopt(
                socket.SOL_SOCKET,
                socket.SO_EXCLUSIVEADDRUSE,
                1
            )
        else:
            self.server_socket.setsockopt(
                socket.SOL_SOCKET,
                socket.SO_REUSEADDR,
                1
            )

        try:
            self.server_socket.bind(("0.0.0.0", self.tcp_port))
            self.server_socket.listen()

        except OSError:
            self.server_socket.close()
            self.server_socket = None
            raise

        self.accept_thread = threading.Thread(
            target=self.accept_connections,
            daemon=True
        )

        self.accept_thread.start()

        self.emit_event(
            f"[*] Listening on TCP port {self.tcp_port}"
        )

    def accept_connections(self):
        """Accept incoming TCP connections."""

        while not self.stop_event.is_set():
            try:
                conn, address = self.server_socket.accept()

            except OSError:
                if self.stop_event.is_set():
                    break

                self.emit_event("[!] TCP accept error.")
                continue

            handler_thread = threading.Thread(
                target=self.handle_incoming_connection,
                args=(conn, address),
                daemon=True
            )

            handler_thread.start()

    # --------------------------------------------------
    # Incoming connection: chat or file?
    # --------------------------------------------------

    def handle_incoming_connection(self, conn, address):
        """
        Read the first header line and decide what this connection is:
            HELLO|name|port            -> chat connection
            FILE|name|port|file|size   -> file connection
        """

        peer_ip = address[0]

        try:
            # A peer that connects but never sends anything must not
            # block this thread forever.
            conn.settimeout(HANDSHAKE_TIMEOUT)

            line = recv_line(conn)
            parts = line.split("|")

            if parts[0] == "HELLO":
                peer_name, peer_port = self.parse_hello(parts)
                conn.settimeout(None)

                self.register_connection(
                    conn,
                    peer_name,
                    peer_ip,
                    peer_port,
                    initiator=(peer_name, peer_port),
                    outgoing=False
                )
                return

            if parts[0] == "FILE":
                self.handle_incoming_file(conn, peer_ip, parts)
                return

            raise ValueError("Unknown connection type.")

        except (OSError, ValueError, ConnectionError) as error:
            if not self.stop_event.is_set():
                self.emit_event(
                    f"[!] Incoming connection from {peer_ip} "
                    f"rejected: {error}"
                )

            try:
                conn.close()
            except OSError:
                pass

    def parse_hello(self, parts):
        if len(parts) != 3:
            raise ValueError("Invalid peer handshake.")

        peer_name = parts[1]
        peer_port = int(parts[2])

        if not peer_name or not 1 <= peer_port <= 65535:
            raise ValueError("Invalid peer information.")

        return peer_name, peer_port

    def send_handshake(self, conn):
        """Identify this peer to the remote side."""

        send_line(conn, f"HELLO|{self.name}|{self.tcp_port}")

    # --------------------------------------------------
    # Register chat connection
    # --------------------------------------------------

    def register_connection(self, conn, peer_name, peer_ip, peer_port,
                            initiator, outgoing):
        """
        Store a chat connection and start its receiver thread.

        If both users type /chat at the same moment, two connections are
        created between the same pair. Both sides then keep the one whose
        initiator (name, port) is smaller, so they always agree.
        Returns False if this new connection was dropped as a duplicate.
        """

        peer_key = (peer_ip, peer_port)

        connection_info = {
            "name": peer_name,
            "ip": peer_ip,
            "port": peer_port,
            "socket": conn,
            "send_lock": threading.Lock(),
            "initiator": initiator,
        }

        with self.connections_lock:
            old_connection = self.connections.get(peer_key)

            if (
                old_connection is not None
                and old_connection["initiator"] != initiator
                and old_connection["initiator"] < initiator
            ):
                # Keep the existing connection, drop the new one.
                keep_new = False
            else:
                keep_new = True
                self.connections[peer_key] = connection_info

        if not keep_new:
            self.close_socket(conn)
            return False

        if old_connection:
            # Replaced (duplicate or reconnect). Its receiver thread
            # will notice it is no longer active and exit silently.
            self.close_socket(old_connection["socket"])

        receiver_thread = threading.Thread(
            target=self.receive_messages,
            args=(peer_key, connection_info),
            daemon=True
        )

        receiver_thread.start()

        if old_connection is None and self.on_connected:
            self.on_connected(peer_key, peer_name, outgoing)

        return True

    # --------------------------------------------------
    # Outgoing connection
    # --------------------------------------------------

    def connect_to_peer(self, peer):
        """
        Connect to a peer selected from UDP discovery.

        peer must contain:
            name, ip, tcp_port
        """

        peer_ip = peer["ip"]
        peer_port = peer["tcp_port"]
        peer_name = peer["name"]

        peer_key = (peer_ip, peer_port)

        with self.connections_lock:
            if peer_key in self.connections:
                return True

        try:
            conn = socket.create_connection(
                (peer_ip, peer_port),
                timeout=CONNECT_TIMEOUT
            )

        except OSError as error:
            self.emit_event(
                f"[!] Cannot connect to {peer_name} "
                f"({peer_ip}:{peer_port}): {error}"
            )
            return False

        try:
            self.send_handshake(conn)
            conn.settimeout(None)

            self.register_connection(
                conn,
                peer_name,
                peer_ip,
                peer_port,
                initiator=(self.name, self.tcp_port),
                outgoing=True
            )

            return True

        except OSError as error:
            self.emit_event(
                f"[!] Cannot connect to {peer_name}: {error}"
            )

            self.close_socket(conn)
            return False

    def is_connection_active(self, peer_key, conn):
        """Check whether this socket is still the active connection."""

        with self.connections_lock:
            current = self.connections.get(peer_key)

            return (
                current is not None
                and current["socket"] is conn
            )

    # --------------------------------------------------
    # Receive messages (one thread per chat connection)
    # --------------------------------------------------

    def receive_messages(self, peer_key, connection_info):
        """Continuously receive messages from one peer."""

        conn = connection_info["socket"]
        peer_name = connection_info["name"]
        reason = None

        try:
            while not self.stop_event.is_set():
                frame_type, payload = receive_frame(conn)

                if frame_type == "MSG":
                    self.emit_message(peer_key, peer_name, payload)

                elif frame_type == "BYE":
                    reason = "left the chat"
                    break

            if reason is None:
                reason = "connection closed"

        except ConnectionError:
            reason = "connection closed"

        except (OSError, ValueError) as error:
            reason = f"connection lost ({error})"

        finally:
            removed = self.remove_connection(peer_key, conn)

            if (
                removed
                and not self.stop_event.is_set()
                and self.on_disconnected
            ):
                self.on_disconnected(peer_key, peer_name, reason)

    # --------------------------------------------------
    # Send messages
    # --------------------------------------------------

    def send_chat_message(self, peer_key, message):
        """Send a message to the selected peer."""

        with self.connections_lock:
            connection_info = self.connections.get(peer_key)

        if connection_info is None:
            self.emit_event("[!] No active connection.")
            return False

        try:
            send_message(
                connection_info["socket"],
                message,
                connection_info["send_lock"]
            )

            return True

        except ValueError as error:
            self.emit_event(f"[!] {error}")
            return False

        except OSError as error:
            removed = self.remove_connection(
                peer_key,
                connection_info["socket"]
            )

            if removed and self.on_disconnected:
                self.on_disconnected(
                    peer_key,
                    connection_info["name"],
                    f"cannot send message ({error})"
                )

            return False

    # --------------------------------------------------
    # Leave chat
    # --------------------------------------------------

    def leave_chat(self, peer_key, quiet=False):
        """Send BYE and close one peer connection."""

        with self.connections_lock:
            connection_info = self.connections.get(peer_key)

        if connection_info is None:
            return

        conn = connection_info["socket"]

        try:
            send_bye(conn, connection_info["send_lock"])
        except OSError:
            pass

        self.remove_connection(peer_key, conn)

        if not quiet:
            self.emit_event(
                f"[*] Disconnected from {connection_info['name']}."
            )

    def remove_connection(self, peer_key, conn):
        """
        Remove a connection only if it is still the registered socket.
        Returns True if it was removed by this call.
        """

        with self.connections_lock:
            current = self.connections.get(peer_key)

            if current is None or current["socket"] is not conn:
                removed = False
            else:
                del self.connections[peer_key]
                removed = True

        self.close_socket(conn)
        return removed

    @staticmethod
    def close_socket(conn):
        try:
            conn.shutdown(socket.SHUT_RDWR)
        except OSError:
            pass

        try:
            conn.close()
        except OSError:
            pass

    def get_connections(self):
        """Return a snapshot of active connections."""

        with self.connections_lock:
            return dict(self.connections)

    # --------------------------------------------------
    # File transfer
    # --------------------------------------------------

    def _track_transfer(self, transfer_id, sock=None):
        with self.transfers_lock:
            entry = self.transfers.setdefault(transfer_id, {})
            if sock is not None:
                entry["socket"] = sock
            entry["thread"] = threading.current_thread()

    def _untrack_transfer(self, transfer_id):
        with self.transfers_lock:
            self.transfers.pop(transfer_id, None)

    def send_file(self, peer_key, path):
        """Start a 'file sender' thread. Returns immediately."""

        with self.connections_lock:
            connection_info = self.connections.get(peer_key)

        if connection_info is None:
            self.emit_event("[!] No active connection.")
            return False

        if not os.path.isfile(path):
            self.emit_event(f"[!] File not found: {path}")
            return False

        transfer_id = next(self.transfer_ids)

        thread = threading.Thread(
            target=self._send_file_worker,
            args=(transfer_id, connection_info, path),
            daemon=True
        )

        thread.start()
        return True

    def _send_file_worker(self, transfer_id, connection_info, path):
        peer_name = connection_info["name"]
        filename = os.path.basename(path)
        size = os.path.getsize(path)
        label = f"-> {peer_name}: {filename}"

        self._track_transfer(transfer_id)

        self.emit_event(
            f"[*] Sending {filename} ({format_size(size)}) "
            f"to {peer_name} ..."
        )

        try:
            send_file(
                connection_info["ip"],
                connection_info["port"],
                self.name,
                self.tcp_port,
                path,
                on_progress=lambda done, total: self.emit_progress(
                    transfer_id, label, done, total
                ),
                on_socket=lambda sock: self._track_transfer(
                    transfer_id, sock
                ),
            )

            self.emit_event(
                f"[*] Sending {filename} ({format_size(size)}) "
                f"... 100% Done."
            )

        except (OSError, TransferError) as error:
            if not self.stop_event.is_set():
                self.emit_event(
                    f"[!] Sending {filename} to {peer_name} failed: "
                    f"{error}"
                )

        finally:
            self.emit_progress(transfer_id, None, 0, 0)
            self._untrack_transfer(transfer_id)

    def handle_incoming_file(self, conn, peer_ip, parts):
        """Receive one file on this connection (receiver thread)."""

        sender_name, _sender_port, filename, size = parse_file_header(
            parts
        )

        transfer_id = next(self.transfer_ids)
        label = f"<- {sender_name}: {filename}"

        self._track_transfer(transfer_id, conn)

        self.emit_event(
            f"[*] Receiving {filename} ({format_size(size)}) "
            f"from {sender_name} ..."
        )

        try:
            final_path = receive_file(
                conn,
                filename,
                size,
                self.downloads_dir,
                on_progress=lambda done, total: self.emit_progress(
                    transfer_id, label, done, total
                ),
            )

            self.emit_event(
                f"[*] Received {os.path.basename(final_path)} from "
                f"{sender_name} ({format_size(size)}) -> {final_path}"
            )

        except (OSError, TransferError) as error:
            if not self.stop_event.is_set():
                self.emit_event(
                    f"[!] Receiving {filename} from {sender_name} "
                    f"failed: {str(error).rstrip('.')}. "
                    f"Partial file deleted."
                )

        finally:
            self.emit_progress(transfer_id, None, 0, 0)
            self._untrack_transfer(transfer_id)
            self.close_socket(conn)

    # --------------------------------------------------
    # Shutdown
    # --------------------------------------------------

    def close(self):
        """Close all TCP connections and stop the server."""

        self.stop_event.set()

        with self.connections_lock:
            connections = list(self.connections.keys())

        for peer_key in connections:
            self.leave_chat(peer_key, quiet=True)

        if self.server_socket:
            try:
                self.server_socket.close()
            except OSError:
                pass

        # Abort running transfers; receivers delete their .part files.
        with self.transfers_lock:
            transfers = list(self.transfers.values())

        for entry in transfers:
            if "socket" in entry:
                self.close_socket(entry["socket"])

        for entry in transfers:
            thread = entry.get("thread")
            if thread is not None and thread is not threading.current_thread():
                thread.join(timeout=2)

        self.emit_event("[*] TCP Chat stopped.")
