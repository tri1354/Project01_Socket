import socket
import threading
import time


# Configuration
UDP_PORT = 9999
BROADCAST_INTERVAL = 3
PEER_TIMEOUT = 10
BUFFER_SIZE = 1024
VALID_STATUSES = {"online", "away"}


class PeerDiscovery:
    def __init__(self, name, tcp_port, broadcast_address, on_event=None):
        self.name = name
        self.tcp_port = tcp_port
        self.broadcast_address = broadcast_address

        self.on_event = on_event

        # Shared peer information
        self.peers = {}
        self.peers_lock = threading.Lock()

        # Current status
        self.status = "online"
        self.status_lock = threading.Lock()

        # Thread control
        self.stop_event = threading.Event()
        self.broadcast_wakeup = threading.Event()

        self.udp_socket = None
        self.threads = []

    # --------------------------------------------------
    # Event output
    # --------------------------------------------------

    def emit_event(self, message):
        if self.on_event:
            self.on_event(message)
        else:
            print(message, flush=True)

    # --------------------------------------------------
    # Socket initialization
    # --------------------------------------------------

    def create_socket(self):
        udp_socket = socket.socket(
            socket.AF_INET,
            socket.SOCK_DGRAM
        )

        udp_socket.setsockopt(
            socket.SOL_SOCKET,
            socket.SO_REUSEADDR,
            1
        )

        if hasattr(socket, "SO_REUSEPORT"):
            try:
                udp_socket.setsockopt(
                    socket.SOL_SOCKET,
                    socket.SO_REUSEPORT,
                    1
                )
            except OSError:
                pass

        udp_socket.settimeout(0.5)

        udp_socket.setsockopt(
            socket.SOL_SOCKET,
            socket.SO_BROADCAST,
            1
        )

        udp_socket.bind(("", UDP_PORT))

        self.udp_socket = udp_socket

    # --------------------------------------------------
    # UDP broadcaster
    # --------------------------------------------------

    def broadcast_presence(self):
        while not self.stop_event.is_set():

            with self.status_lock:
                current_status = self.status

            message = (
                f"HELLO|{self.name}|"
                f"{self.tcp_port}|{current_status}"
            )

            try:
                self.udp_socket.sendto(
                    message.encode("utf-8"),
                    (self.broadcast_address, UDP_PORT)
                )

            except OSError as error:
                if not self.stop_event.is_set():
                    self.emit_event(
                        f"[!] UDP broadcast error: {error}"
                    )

            self.broadcast_wakeup.wait(
                timeout=BROADCAST_INTERVAL
            )

            self.broadcast_wakeup.clear()

    # --------------------------------------------------
    # Parse presence
    # --------------------------------------------------

    def parse_presence(self, data):
        try:
            message = data.decode("utf-8").strip()
            parts = message.split("|")

            if len(parts) != 4:
                return None

            message_type, name, tcp_port, status = parts

            if message_type != "HELLO":
                return None

            if not name:
                return None

            if status not in VALID_STATUSES:
                return None

            tcp_port = int(tcp_port)

            if not 1 <= tcp_port <= 65535:
                return None

            return {
                "name": name,
                "tcp_port": tcp_port,
                "status": status
            }

        except (UnicodeDecodeError, ValueError):
            return None

    # --------------------------------------------------
    # UDP listener
    # --------------------------------------------------

    def listen_for_peers(self):
        while not self.stop_event.is_set():

            try:
                data, address = self.udp_socket.recvfrom(
                    BUFFER_SIZE
                )

            except socket.timeout:
                continue

            except OSError as error:
                if not self.stop_event.is_set():
                    self.emit_event(
                        f"[!] UDP listener error: {error}"
                    )
                break

            peer = self.parse_presence(data)

            if peer is None:
                continue

            peer_name = peer["name"]
            peer_tcp_port = peer["tcp_port"]
            peer_status = peer["status"]

            # Ignore own presence
            if (
                peer_name == self.name
                and peer_tcp_port == self.tcp_port
            ):
                continue

            peer_ip = address[0]
            peer_key = (peer_ip, peer_tcp_port)

            with self.peers_lock:

                is_new_peer = peer_key not in self.peers

                old_status = None

                if not is_new_peer:
                    old_status = self.peers[peer_key]["status"]

                self.peers[peer_key] = {
                    "name": peer_name,
                    "ip": peer_ip,
                    "tcp_port": peer_tcp_port,
                    "status": peer_status,
                    "last_seen": time.monotonic()
                }

            if is_new_peer:
                self.emit_event(
                    f"[*] {peer_name} is now online "
                    f"({peer_ip}:{peer_tcp_port})"
                )

            elif old_status != peer_status:
                self.emit_event(
                    f"[*] {peer_name} changed status: "
                    f"{old_status} -> {peer_status}"
                )

    # --------------------------------------------------
    # Remove inactive peers
    # --------------------------------------------------

    def remove_inactive_peers(self):

        while not self.stop_event.wait(0.5):

            current_time = time.monotonic()
            offline_peers = []

            with self.peers_lock:

                for peer_key, peer_info in list(
                    self.peers.items()
                ):

                    elapsed = (
                        current_time - peer_info["last_seen"]
                    )

                    if elapsed > PEER_TIMEOUT:
                        offline_peers.append(
                            peer_info["name"]
                        )

                        del self.peers[peer_key]

            for peer_name in offline_peers:
                self.emit_event(
                    f"[*] {peer_name} is now offline."
                )

    # --------------------------------------------------
    # Public methods
    # --------------------------------------------------

    def get_peers(self):
        """Return a snapshot of discovered peers."""

        with self.peers_lock:
            return list(self.peers.values())

    def change_status(self, new_status):

        if new_status not in VALID_STATUSES:
            self.emit_event(
                "[!] Usage: /status <online|away>"
            )
            return False

        with self.status_lock:

            if self.status == new_status:
                self.emit_event(
                    f"[*] Your status is already {new_status}."
                )
                return True

            self.status = new_status

        self.emit_event(
            f"[*] Your status is now {new_status}."
        )

        # Broadcast new status immediately
        self.broadcast_wakeup.set()

        return True

    # --------------------------------------------------
    # Start service
    # --------------------------------------------------

    def start(self):

        if self.udp_socket is not None:
            return True

        try:
            self.create_socket()

        except OSError as error:
            self.emit_event(
                f"[!] Cannot start UDP socket: {error}"
            )
            return False

        self.threads = [
            threading.Thread(
                target=self.broadcast_presence,
                daemon=True
            ),
            threading.Thread(
                target=self.listen_for_peers,
                daemon=True
            ),
            threading.Thread(
                target=self.remove_inactive_peers,
                daemon=True
            )
        ]

        for thread in self.threads:
            thread.start()

        self.emit_event(
            f"[*] Broadcasting presence on UDP port {UDP_PORT}"
        )

        return True

    # --------------------------------------------------
    # Stop service
    # --------------------------------------------------

    def stop(self):

        self.stop_event.set()
        self.broadcast_wakeup.set()

        if self.udp_socket is not None:
            try:
                self.udp_socket.close()
            except OSError:
                pass

            self.udp_socket = None

        for thread in self.threads:
            thread.join(timeout=1)

        self.threads.clear()

        self.emit_event("[*] Peer Discovery stopped.")

# --------------------------------------------------
# Standalone test (Milestone 2):
#   python udp/peer_discovery.py --name Alice --tcp-port 5001 --bcast 127.255.255.255
# The full application (main.py) imports PeerDiscovery instead.
# --------------------------------------------------

if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(description="UDP peer discovery test")
    parser.add_argument("--name", required=True)
    parser.add_argument("--tcp-port", type=int, required=True)
    parser.add_argument("--bcast", default="255.255.255.255")
    args = parser.parse_args()

    if not 1 <= args.tcp_port <= 65535:
        parser.error("--tcp-port must be between 1 and 65535")

    if "|" in args.name or not args.name.strip():
        parser.error("Name must be non-empty and cannot contain '|'")

    discovery = PeerDiscovery(args.name.strip(), args.tcp_port, args.bcast)

    if discovery.start():
        print("Commands: /list, /status <online|away>, /quit")

        try:
            while True:
                command = input("> ").strip()
                parts = command.split(maxsplit=1)

                if command == "/quit":
                    break
                elif command == "/list":
                    peers = sorted(discovery.get_peers(), key=lambda p: p["name"].lower())
                    if not peers:
                        print("No other users are online.")
                    for i, p in enumerate(peers, start=1):
                        print(f"{i}. {p['name']} ({p['ip']}) TCP:{p['tcp_port']} {p['status']}")
                elif parts and parts[0] == "/status" and len(parts) == 2:
                    discovery.change_status(parts[1].lower())
                elif command:
                    print("[!] Unknown command.")

        except (EOFError, KeyboardInterrupt):
            pass

        finally:
            discovery.stop()
