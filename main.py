import argparse
import threading
from udp.peer_discovery2 import PeerDiscovery
from tcp.chat_node import ChatNode


class LANChatApplication:
    def __init__(self, name, tcp_port, broadcast_address):
        self.name = name
        self.tcp_port = tcp_port
        self.broadcast_address = broadcast_address

        # M2: UDP Peer Discovery
        self.discovery = PeerDiscovery(
            name=name,
            tcp_port=tcp_port,
            broadcast_address=broadcast_address,
            on_event=self.handle_event
        )

        # M3: TCP Chat
        self.chat_node = ChatNode(
            name=name,
            tcp_port=tcp_port,
            on_message=self.handle_incoming_message,
            on_event=self.handle_event
        )

        # Currently selected chat peer
        self.current_peer_key = None

        # Protect application output
        self.print_lock = threading.Lock()

    # --------------------------------------------------
    # Console output
    # --------------------------------------------------

    def safe_print(self, message):
        with self.print_lock:
            print(message, flush=True)

    def handle_event(self, message):
        self.safe_print(message)

    def handle_incoming_message(self, peer_name, message):
        self.safe_print(f"\n[{peer_name}] {message}")

    # --------------------------------------------------
    # Peer list
    # --------------------------------------------------

    def get_sorted_peers(self):
        peers = self.discovery.get_peers()

        return sorted(
            peers,
            key=lambda peer: peer["name"].lower()
        )

    def show_peers(self):
        peers = self.get_sorted_peers()

        self.safe_print("\n========== ONLINE USERS ==========")

        if not peers:
            self.safe_print("No other users are online.")
            self.safe_print("==================================")
            return

        for index, peer in enumerate(peers, start=1):
            self.safe_print(
                f"{index}. {peer['name']} "
                f"({peer['ip']}) "
                f"TCP:{peer['tcp_port']} "
                f"{peer['status']}"
            )

        self.safe_print("==================================")

    # --------------------------------------------------
    # Chat selection
    # --------------------------------------------------

    def select_peer(self, identifier):
        """
        Select a peer using its name or list number.
        """

        peers = self.get_sorted_peers()

        if not peers:
            self.safe_print("[!] No online peers available.")
            return None

        # Select by number
        if identifier.isdigit():
            index = int(identifier)

            if not 1 <= index <= len(peers):
                self.safe_print("[!] Invalid peer number.")
                return None

            return peers[index - 1]

        # Select by name
        for peer in peers:
            if peer["name"].lower() == identifier.lower():
                return peer

        self.safe_print(f"[!] Peer '{identifier}' not found.")
        return None

    def start_chat(self, identifier):
        peer = self.select_peer(identifier)

        if peer is None:
            return

        peer_key = (peer["ip"], peer["tcp_port"])

        success = self.chat_node.connect_to_peer(peer)

        if success:
            self.current_peer_key = peer_key
            self.safe_print(
                f"[*] Current chat partner: {peer['name']}"
            )

    # --------------------------------------------------
    # Current chat
    # --------------------------------------------------

    def get_current_peer(self):
        """
        Return the currently selected connection.

        If the remote peer initiated the only connection,
        select that connection automatically.
        """

        connections = self.chat_node.get_connections()

        if self.current_peer_key in connections:
            return self.current_peer_key

        self.current_peer_key = None

        if len(connections) == 1:
            self.current_peer_key = next(iter(connections))
            return self.current_peer_key

        return None

    def leave_chat(self):
        peer_key = self.get_current_peer()

        if peer_key is None:
            self.safe_print("[!] You are not in a chat.")
            return

        self.chat_node.leave_chat(peer_key)
        self.current_peer_key = None

    def send_chat_message(self, message):
        peer_key = self.get_current_peer()

        if peer_key is None:
            self.safe_print(
                "[!] No active chat. Use /chat <name|number>."
            )
            return

        success = self.chat_node.send_chat_message(
            peer_key,
            message
        )

        if success:
            self.safe_print(f"[{self.name}] {message}")

    # --------------------------------------------------
    # Commands
    # --------------------------------------------------

    def show_help(self):
        self.safe_print(
            "\n========== COMMANDS ==========\n"
            "/list                  Show online users\n"
            "/chat <name|number>    Start a chat\n"
            "/leave                 Leave current chat\n"
            "/status <online|away>  Change your status\n"
            "/help                  Show commands\n"
            "/quit                  Exit application\n"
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
                self.safe_print(
                    "[!] Usage: /status <online|away>"
                )
                return

            self.discovery.change_status(parts[1].lower())

        elif action == "/chat":
            if len(parts) != 2:
                self.safe_print(
                    "[!] Usage: /chat <name|number>"
                )
                return

            self.start_chat(parts[1])

        elif action == "/leave":
            self.leave_chat()

        elif action == "/help":
            self.show_help()

        elif action == "/quit":
            raise SystemExit

        elif action.startswith("/"):
            self.safe_print(
                "[!] Unknown command. Type /help."
            )

        else:
            self.send_chat_message(command)

    # --------------------------------------------------
    # Application lifecycle
    # --------------------------------------------------

    def start(self):
        self.safe_print("=" * 45)
        self.safe_print("       LAN CHAT APPLICATION")
        self.safe_print("=" * 45)

        self.safe_print(f"[*] Your name: {self.name}")
        self.safe_print(f"[*] TCP port: {self.tcp_port}")
        self.safe_print("[*] UDP port: 9999")

        if not self.discovery.start():
            return

        try:
            self.chat_node.start_server()

            self.show_help()

            while True:
                try:
                    command = input("\n> ")

                except EOFError:
                    break

                self.handle_command(command)

        except (KeyboardInterrupt, SystemExit):
            self.safe_print("\n[*] Shutting down application.")

        except OSError as error:
            self.safe_print(f"[!] Application error: {error}")

        finally:
            self.chat_node.close()
            self.discovery.stop()

            self.safe_print("[*] Application stopped.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(
        description="LAN Chat Application"
    )

    parser.add_argument(
        "--name",
        required=True,
        help="Your display name"
    )

    parser.add_argument(
        "--port",
        type=int,
        required=True,
        help="TCP listening port"
    )

    parser.add_argument(
        "--bcast",
        default="255.255.255.255",
        help="UDP broadcast address"
    )

    args = parser.parse_args()

    if not 1 <= args.port <= 65535:
        parser.error("--port must be between 1 and 65535")

    if "|" in args.name or not args.name.strip():
        parser.error("Name must be non-empty and cannot contain '|'")

    app = LANChatApplication(
        name=args.name.strip(),
        tcp_port=args.port,
        broadcast_address=args.bcast
    )

    app.start()