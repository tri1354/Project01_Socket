import argparse
import socket
import threading
import time


# Configuration
UDP_PORT = 9999
BROADCAST_INTERVAL = 3
PEER_TIMEOUT = 10
BUFFER_SIZE = 1024
VALID_STATUSES = {"online", "away"}


# Peer Discovery
class PeerDiscovery:
    def __init__(self, name, tcp_port, broadcast_address):
        self.name = name
        self.tcp_port = tcp_port
        self.broadcast_address = broadcast_address

        # Shared peer information
        self.peers = {}
        self.peers_lock = threading.Lock()

        # Shared current status
        self.status = "online"
        self.status_lock = threading.Lock()

        # Control threads
        self.stop_event = threading.Event()
        self.broadcast_wakeup = threading.Event()

        # Protect console output
        self.print_lock = threading.Lock()

        self.udp_socket = None

    # Console output
    def safe_print(self, message):
        with self.print_lock:
            print(message, flush=True)

    # Socket initialization
    def create_socket(self):
        udp_socket = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        # Allow multiple instances to bind UDP port 9999
        udp_socket.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        if hasattr(socket, "SO_REUSEPORT"):          # needed on macOS/BSD
            try:
                udp_socket.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEPORT, 1)
            except OSError:
                pass
        # Avoid blocking forever when receiving
        udp_socket.settimeout(0.5)
        udp_socket.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
        udp_socket.bind(("", UDP_PORT))              # "" = all interfaces

        self.udp_socket = udp_socket

    # UDP Broadcaster
    def broadcast_presence(self):
        while not self.stop_event.is_set():
            with self.status_lock:
                current_status = self.status
            # Construct presence message
            message = f"HELLO|{self.name}|{self.tcp_port}|{current_status}"
            try:
                self.udp_socket.sendto(message.encode("utf-8"), (self.broadcast_address, UDP_PORT))
                self.safe_print(f"[*] Presence sent: {message}")
            except OSError as error:
                if not self.stop_event.is_set():
                    self.safe_print(f"[!] Broadcast error: {error}")
            # Wait 3 seconds or until status changes
            self.broadcast_wakeup.wait(timeout=BROADCAST_INTERVAL)
            self.broadcast_wakeup.clear()

    # Parse UDP presence message
    def parse_presence(self, data):
        try:
            message = data.decode("utf-8").strip()
            parts = message.split("|")

            message_type, name, tcp_port, status = parts
            tcp_port = int(tcp_port)
            if len(parts) != 4:
                return None
            if message_type != "HELLO":
                return None
            if not name:
                return None
            if status not in VALID_STATUSES:
                return None
            if not 1 <= tcp_port <= 65535:
                return None
            return {
                "name": name,
                "tcp_port": tcp_port,
                "status": status
            }
        except (UnicodeDecodeError, ValueError):
            return None

    # UDP Listener
    def listen_for_peers(self):
        while not self.stop_event.is_set():
            try:
                data, address = self.udp_socket.recvfrom(BUFFER_SIZE)
            except socket.timeout:
                continue
            except OSError as error:
                if not self.stop_event.is_set():
                    self.safe_print(f"[!] UDP listener error: {error}")
                break

            peer = self.parse_presence(data)
            if peer is None:
                self.safe_print("[!] Ignored invalid presence message.")
                continue
            peer_name = peer["name"]
            peer_tcp_port = peer["tcp_port"]
            peer_status = peer["status"]

            # Ignore our own broadcast
            if (peer_name == self.name and peer_tcp_port == self.tcp_port):
                continue

            peer_ip = address[0]
            # Use IP + TCP port as peer identity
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
                self.safe_print(f"\n[*] {peer_name} is now online ({peer_ip}:{peer_tcp_port})")
            elif old_status != peer_status:
                self.safe_print(f"\n[*] {peer_name} changed status: {old_status} -> {peer_status}")

    # Remove inactive peers
    def remove_inactive_peers(self):
        while not self.stop_event.wait(0.5):
            current_time = time.monotonic()
            offline_peers = []

            with self.peers_lock:
                for peer_key, peer_info in list(self.peers.items()):
                    elapsed = (current_time - peer_info["last_seen"])
                    if elapsed > PEER_TIMEOUT:
                        offline_peers.append(peer_info["name"])
                        del self.peers[peer_key]

            for peer_name in offline_peers:
                self.safe_print(f"\n[*] {peer_name} is now offline.")

    # /list command
    def show_peers(self):
        with self.peers_lock:
            peer_list = list(self.peers.values())
        self.safe_print("\n========== ONLINE USERS ==========")
        if not peer_list:
            self.safe_print("No other users are online.")
            return
        peer_list.sort(key=lambda peer: peer["name"].lower())

        for index, peer in enumerate(peer_list, start=1):
            self.safe_print(f"{index}. {peer['name']} ({peer['ip']}) TCP:{peer['tcp_port']} {peer['status']}")
        self.safe_print("==================================")

    # /status command
    def change_status(self, new_status):
        if new_status not in VALID_STATUSES:
            self.safe_print("[!] Usage: /status <online|away>")
            return

        with self.status_lock:
            if self.status == new_status:
                self.safe_print(f"[*] Your status is already {new_status}.")
                return
            self.status = new_status
        self.safe_print(f"[*] Your status is now {new_status}.")
        self.broadcast_wakeup.set()    # Broadcast the new status immediately

    # Commands
    def show_help(self):
        self.safe_print(
            "\n========== COMMANDS ==========\n"
            "/list                 Show online users\n"
            "/status <online|away> Change your status\n"
            "/help                 Show commands\n"
            "/quit                 Exit program\n"
            "=============================="
        )

    def handle_command(self, command):
        parts = command.strip().split(maxsplit=1)
        if not parts:
            return

        action = parts[0].lower()
        if action == "/list":
            self.show_peers()
        elif action == "/status":
            if len(parts) != 2:
                self.safe_print("[!] Usage: /status <online|away>")
                return
            self.change_status(parts[1].lower())
        elif action == "/help":
            self.show_help()
        elif action == "/quit":
            self.stop_event.set()
            self.broadcast_wakeup.set()
        else:
            self.safe_print("[!] Unknown command. Type /help.")

    # Main application
    def start(self):
        try:
            self.create_socket()
        except OSError as error:
            self.safe_print(f"[!] Cannot start UDP socket: {error}")
            return

        self.safe_print("=" * 45)
        self.safe_print("       UDP PEER DISCOVERY")
        self.safe_print("=" * 45)
        self.safe_print(f"[*] Your name: {self.name}")
        self.safe_print(f"[*] TCP port: {self.tcp_port}")
        self.safe_print(f"[*] UDP port: {UDP_PORT}")
        self.safe_print(f"[*] Broadcast address: {self.broadcast_address}")
        self.safe_print("[*] Broadcasting presence every 3 seconds.")
        self.safe_print("[*] Peer timeout: 10 seconds.")

        # Create background threads
        broadcaster_thread = threading.Thread(target=self.broadcast_presence)
        listener_thread = threading.Thread(target=self.listen_for_peers)
        cleanup_thread = threading.Thread(target=self.remove_inactive_peers)
        try:
            broadcaster_thread.start()
            listener_thread.start()
            cleanup_thread.start()
            self.show_help()
            while not self.stop_event.is_set():
                try:
                    command = input("\n> ")
                except EOFError:
                    break
                self.handle_command(command)
        except KeyboardInterrupt:
            self.safe_print("\n[*] Interrupted by user.")
        finally:
            self.stop_event.set()
            self.broadcast_wakeup.set()
            if self.udp_socket is not None:
                self.udp_socket.close()
            self.safe_print("[*] Peer Discovery stopped.")



if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument( "--name", required=True)
    parser.add_argument("--tcp-port", type=int, required=True)
    parser.add_argument("--bcast", default="255.255.255.255")
    
    args = parser.parse_args()
    if not 1 <= args.tcp_port <= 65535:
        parser.error("--tcp-port must be between 1 and 65535")
    if "|" in args.name or not args.name.strip():
        parser.error("Name must be non-empty and cannot contain '|'")
    discovery = PeerDiscovery(
        name=args.name.strip(),
        tcp_port=args.tcp_port,
        broadcast_address=args.bcast
    )
    discovery.start()