import socket
import threading
from tcp.protocol import (
    receive_frame,
    send_message,
    send_bye
)


class ChatNode:
    def __init__(self, name, tcp_port, on_message=None, on_event=None):
        self.name = name
        self.tcp_port = tcp_port

        self.on_message = on_message
        self.on_event = on_event

        # Active connections:
        # key = (peer_ip, peer_tcp_port)
        self.connections = {}
        self.connections_lock = threading.Lock()

        self.server_socket = None
        self.stop_event = threading.Event()

        self.accept_thread = None

    def emit_event(self, message):
        if self.on_event:
            self.on_event(message)
        else:
            print(message, flush=True)

    def emit_message(self, peer_name, message):
        if self.on_message:
            self.on_message(peer_name, message)
        else:
            print(f"\n[{peer_name}] {message}", flush=True)

    # --------------------------------------------------
    # TCP Server
    # --------------------------------------------------

    def start_server(self):
        """Create TCP listening socket and start acceptor thread."""

        self.server_socket = socket.socket(
            socket.AF_INET,
            socket.SOCK_STREAM
        )

        self.server_socket.setsockopt(
            socket.SOL_SOCKET,
            socket.SO_REUSEADDR,
            1
        )

        self.server_socket.bind(("0.0.0.0", self.tcp_port))
        self.server_socket.listen()

        self.accept_thread = threading.Thread(
            target=self.accept_connections,
            daemon=True
        )

        self.accept_thread.start()

        self.emit_event(
            f"[*] TCP server listening on port {self.tcp_port}"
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
    # Peer handshake
    # --------------------------------------------------

    def receive_handshake(self, conn):
        """Receive HELLO|name|tcp_port\\n."""

        data = bytearray()

        while b"\n" not in data:
            chunk = conn.recv(1)

            if not chunk:
                raise ConnectionError("Peer disconnected during handshake.")

            data.extend(chunk)

            if len(data) > 256:
                raise ValueError("Handshake is too long.")

        line, remaining = bytes(data).split(b"\n", 1)

        if remaining:
            raise ValueError("Unexpected data after handshake.")

        parts = line.decode("utf-8").split("|")

        if len(parts) != 3 or parts[0] != "HELLO":
            raise ValueError("Invalid peer handshake.")

        peer_name = parts[1]
        peer_port = int(parts[2])

        if not peer_name or not 1 <= peer_port <= 65535:
            raise ValueError("Invalid peer information.")

        return peer_name, peer_port

    def send_handshake(self, conn):
        """Identify this peer to the remote side."""

        message = f"HELLO|{self.name}|{self.tcp_port}\n"

        conn.sendall(message.encode("utf-8"))

    # --------------------------------------------------
    # Register connection
    # --------------------------------------------------

    def register_connection(self, conn, peer_name, peer_ip, peer_port):
        """Store a connection and start its receiver thread."""

        peer_key = (peer_ip, peer_port)

        connection_info = {
            "name": peer_name,
            "ip": peer_ip,
            "port": peer_port,
            "socket": conn,
            "send_lock": threading.Lock()
        }

        with self.connections_lock:
            old_connection = self.connections.get(peer_key)

            # Replace an existing connection to the same peer.
            self.connections[peer_key] = connection_info

        if old_connection:
            try:
                old_connection["socket"].close()
            except OSError:
                pass

        receiver_thread = threading.Thread(
            target=self.receive_messages,
            args=(peer_key, connection_info),
            daemon=True
        )

        receiver_thread.start()

        self.emit_event(
            f"[*] Connected to {peer_name} ({peer_ip}:{peer_port})"
        )

    # --------------------------------------------------
    # Incoming connection
    # --------------------------------------------------

    def handle_incoming_connection(self, conn, address):
        """Handle a connection initiated by another peer."""

        peer_ip = address[0]

        try:
            peer_name, peer_port = self.receive_handshake(conn)

            self.register_connection(
                conn,
                peer_name,
                peer_ip,
                peer_port
            )

        except (OSError, ValueError, ConnectionError) as error:
            self.emit_event(f"[!] Incoming connection rejected: {error}")

            try:
                conn.close()
            except OSError:
                pass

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
                self.emit_event(
                    f"[*] Already connected to {peer_name}."
                )
                return True

        conn = socket.socket(
            socket.AF_INET,
            socket.SOCK_STREAM
        )

        try:
            conn.connect((peer_ip, peer_port))

            self.send_handshake(conn)

            self.register_connection(
                conn,
                peer_name,
                peer_ip,
                peer_port
            )

            return True

        except (OSError, ValueError) as error:
            self.emit_event(
                f"[!] Cannot connect to {peer_name}: {error}"
            )

            conn.close()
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
    # Receive messages
    # --------------------------------------------------

    def receive_messages(self, peer_key, connection_info):
        """Continuously receive messages from one peer."""

        conn = connection_info["socket"]
        peer_name = connection_info["name"]

        try:
            while not self.stop_event.is_set():
                frame_type, payload = receive_frame(conn)

                if frame_type == "MSG":
                    self.emit_message(peer_name, payload)

                elif frame_type == "BYE":
                    self.emit_event(
                        f"[*] {peer_name} left the chat."
                    )
                    break

        except (OSError, ValueError, ConnectionError) as error:
            if (
                not self.stop_event.is_set()
                and self.is_connection_active(peer_key, conn)
            ):
                self.emit_event(
                    f"[!] Connection with {peer_name} ended: {error}"
                )

        finally:
            self.remove_connection(peer_key, conn)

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

        except OSError as error:
            self.emit_event(f"[!] Cannot send message: {error}")
            self.remove_connection(
                peer_key,
                connection_info["socket"]
            )
            return False

    # --------------------------------------------------
    # Leave chat
    # --------------------------------------------------

    def leave_chat(self, peer_key):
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

        self.emit_event(
            f"[*] Disconnected from {connection_info['name']}."
        )

    def remove_connection(self, peer_key, conn):
        """Remove a connection only if it is still the registered socket."""

        with self.connections_lock:
            current = self.connections.get(peer_key)

            if current is None or current["socket"] is not conn:
                return

            del self.connections[peer_key]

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
    # Shutdown
    # --------------------------------------------------

    def close(self):
        """Close all TCP connections and stop the server."""

        self.stop_event.set()

        with self.connections_lock:
            connections = list(self.connections.items())

        for peer_key, info in connections:
            self.leave_chat(peer_key)

        if self.server_socket:
            try:
                self.server_socket.close()
            except OSError:
                pass

        self.emit_event("[*] TCP Chat stopped.")