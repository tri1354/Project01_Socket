import argparse
import threading
from collections import defaultdict

from tcp.chat_node import ChatNode
from udp.peer_discovery import PeerDiscovery
from ui.console import Console


class LANChatApplication:
    def __init__(self, name, tcp_port, broadcast_address, downloads_dir):
        self.name = name
        self.tcp_port = tcp_port
        self.broadcast_address = broadcast_address

        # Screen: protected input line + lock for all output
        self.console = Console()

        # M2: UDP Peer Discovery
        self.discovery = PeerDiscovery(
            name=name,
            tcp_port=tcp_port,
            broadcast_address=broadcast_address,
            on_event=self.handle_event
        )

        # M3/M4: TCP Chat + File transfer
        self.chat_node = ChatNode(
            name=name,
            tcp_port=tcp_port,
            downloads_dir=downloads_dir,
            on_message=self.handle_incoming_message,
            on_event=self.handle_event,
            on_connected=self.handle_connected,
            on_disconnected=self.handle_disconnected,
            on_progress=self.handle_progress
        )

        # Shared chat state (protected by state_lock):
        #   current_peer_key : who normal text is sent to
        #   histories        : peer_key -> list of displayed lines
        #   unread           : peer_key -> lines not shown yet
        self.state_lock = threading.RLock()
        self.current_peer_key = None
        self.histories = defaultdict(list)
        self.unread = defaultdict(list)
        self.peer_names = {}

        # Last progress step printed (non-interactive mode only)
        self.progress_steps = {}

    # --------------------------------------------------
    # Console output
    # --------------------------------------------------

    def safe_print(self, message):
        self.console.print(message)

    def handle_event(self, message):
        self.safe_print(message)

    # --------------------------------------------------
    # Callbacks from ChatNode (background threads)
    # --------------------------------------------------

    def handle_connected(self, peer_key, peer_name, outgoing):
        with self.state_lock:
            self.peer_names[peer_key] = peer_name

            if outgoing:
                self.safe_print(
                    f"[*] Connected to {peer_name} "
                    f"({peer_key[0]}:{peer_key[1]})"
                )
                return

            # Someone opened a chat with us.
            if self.current_peer_key is None:
                self.current_peer_key = peer_key
                self.safe_print(
                    f"[*] {peer_name} ({peer_key[0]}:{peer_key[1]}) "
                    f"started a chat with you. Now chatting with "
                    f"{peer_name}."
                )
            else:
                self.safe_print(
                    f"[*] {peer_name} ({peer_key[0]}:{peer_key[1]}) "
                    f"connected. Type /chat {peer_name} to switch."
                )

    def handle_incoming_message(self, peer_key, peer_name, message):
        line = f"[{peer_name}] {message}"

        with self.state_lock:
            self.peer_names[peer_key] = peer_name
            self.histories[peer_key].append(line)

            if peer_key == self.current_peer_key:
                self.safe_print(line)
                return

            # Not the current partner: store it and notify.
            self.unread[peer_key].append(line)
            count = len(self.unread[peer_key])

            self.safe_print(
                f"[*] New message from {peer_name} ({count} unread)"
            )

    def handle_disconnected(self, peer_key, peer_name, reason):
        with self.state_lock:
            if peer_key == self.current_peer_key:
                self.current_peer_key = None
                self.safe_print(
                    f"[*] {peer_name} {reason}. "
                    f"Back to the main prompt (/list, /chat)."
                )
            else:
                self.safe_print(f"[*] {peer_name} {reason}.")

    def handle_progress(self, transfer_id, label, done, total):
        if label is None:                          # transfer finished
            self.console.clear_status(transfer_id)
            self.progress_steps.pop(transfer_id, None)
            return

        percent = 100 if total == 0 else done * 100 // total

        if self.console.interactive:
            # Shown in front of the prompt and updated in place:
            # [-> Minh: slides.pdf 42%] > typed text
            self.console.set_status(transfer_id, f"{label} {percent}%")
            return

        # Plain mode (no real terminal): print every 25%
        step = percent // 25

        if step > self.progress_steps.get(transfer_id, -1):
            self.progress_steps[transfer_id] = step
            self.safe_print(f"[*] {label} ... {percent}%")

    # --------------------------------------------------
    # Peer list
    # --------------------------------------------------

    def get_sorted_peers(self):
        peers = self.discovery.get_peers()

        return sorted(
            peers,
            key=lambda peer: (peer["name"].lower(), peer["ip"],
                              peer["tcp_port"])
        )

    def show_peers(self):
        peers = self.get_sorted_peers()
        connections = self.chat_node.get_connections()
        lines = ["========== ONLINE USERS =========="]

        if not peers:
            lines.append("No other users are online.")

        with self.state_lock:
            for index, peer in enumerate(peers, start=1):
                key = (peer["ip"], peer["tcp_port"])
                extra = []

                if key == self.current_peer_key:
                    extra.append("current chat")
                elif key in connections:
                    extra.append("connected")

                if self.unread.get(key):
                    extra.append(f"{len(self.unread[key])} unread")

                lines.append(
                    f"{index}. {peer['name']} ({peer['ip']}) "
                    f"TCP:{peer['tcp_port']} {peer['status']}"
                    + (f"  [{', '.join(extra)}]" if extra else "")
                )

        lines.append("==================================")
        self.safe_print("\n".join(lines))

    # --------------------------------------------------
    # Chat selection
    # --------------------------------------------------

    def select_peer(self, identifier):
        """
        Select a peer using its name or list number (from /list).
        Also finds connected peers that are no longer broadcasting.
        """

        peers = self.get_sorted_peers()

        # Select by number
        if identifier.isdigit():
            index = int(identifier)

            if not 1 <= index <= len(peers):
                self.safe_print(
                    "[!] Invalid peer number. Type /list to see numbers."
                )
                return None

            return peers[index - 1]

        # Select by name (online list first, then open connections)
        for peer in peers:
            if peer["name"].lower() == identifier.lower():
                return peer

        for key, info in self.chat_node.get_connections().items():
            if info["name"].lower() == identifier.lower():
                return {"name": info["name"], "ip": key[0],
                        "tcp_port": key[1]}

        self.safe_print(
            f"[!] Peer '{identifier}' not found. Type /list."
        )
        return None

    def start_chat(self, identifier):
        peer = self.select_peer(identifier)

        if peer is None:
            return

        peer_key = (peer["ip"], peer["tcp_port"])

        with self.state_lock:
            if peer_key == self.current_peer_key:
                self.safe_print(
                    f"[*] You are already chatting with {peer['name']}."
                )
                return

        # May block a few seconds if the peer is unreachable.
        if not self.chat_node.connect_to_peer(peer):
            return

        with self.state_lock:
            self.peer_names[peer_key] = peer["name"]
            self.current_peer_key = peer_key
            unread = self.unread.pop(peer_key, [])

            if unread:
                self.safe_print(
                    f"[*] Switched to {peer['name']} - "
                    f"{len(unread)} unread:\n" + "\n".join(unread)
                )
            else:
                self.safe_print(f"[*] Now chatting with {peer['name']}.")

    # --------------------------------------------------
    # Current chat
    # --------------------------------------------------

    def get_current_peer(self):
        """Return the current chat partner if still connected."""

        connections = self.chat_node.get_connections()

        with self.state_lock:
            if self.current_peer_key in connections:
                return self.current_peer_key

            self.current_peer_key = None
            return None

    def leave_chat(self):
        peer_key = self.get_current_peer()

        if peer_key is None:
            self.safe_print("[!] You are not in a chat.")
            return

        with self.state_lock:
            self.current_peer_key = None

        self.chat_node.leave_chat(peer_key)

    def send_chat_message(self, message):
        peer_key = self.get_current_peer()

        if peer_key is None:
            self.safe_print(
                "[!] No active chat. Use /chat <name|number>."
            )
            return

        if self.chat_node.send_chat_message(peer_key, message):
            line = f"[{self.name}] {message}"

            with self.state_lock:
                self.histories[peer_key].append(line)
                self.safe_print(line)

    def send_file(self, path):
        peer_key = self.get_current_peer()

        if peer_key is None:
            self.safe_print(
                "[!] No active chat. Use /chat <name|number> first."
            )
            return

        path = path.strip().strip('"').strip("'")

        # Runs in its own "file sender" thread: chat keeps working.
        self.chat_node.send_file(peer_key, path)

    # --------------------------------------------------
    # Commands
    # --------------------------------------------------

    def show_help(self):
        self.safe_print(
            "========== COMMANDS ==========\n"
            "/list                  Show online users\n"
            "/chat <name|number>    Open / switch chat\n"
            "<any text>             Send a message to current partner\n"
            "/send <file>           Send a file to current partner\n"
            "/leave                 Close the current chat\n"
            "/status <online|away>  Change your status\n"
            "/help                  Show commands\n"
            "/quit                  Exit application\n"
            "=============================="
        )

    def handle_command(self, command):
        if not command.strip():
            return

        if not command.startswith("/"):
            self.send_chat_message(command)
            return

        # Echo the command above the input line, like a normal shell.
        self.safe_print(f"> {command}")

        parts = command.strip().split(maxsplit=1)
        action = parts[0].lower()
        argument = parts[1] if len(parts) == 2 else ""

        if action == "/list":
            self.show_peers()

        elif action == "/status":
            if not argument:
                self.safe_print("[!] Usage: /status <online|away>")
                return

            self.discovery.change_status(argument.lower())

        elif action == "/chat":
            if not argument:
                self.safe_print("[!] Usage: /chat <name|number>")
                return

            self.start_chat(argument)

        elif action == "/send":
            if not argument:
                self.safe_print("[!] Usage: /send <file>")
                return

            self.send_file(argument)

        elif action == "/leave":
            self.leave_chat()

        elif action == "/help":
            self.show_help()

        elif action == "/quit":
            raise SystemExit

        else:
            self.safe_print(
                f"[!] Unknown command: {action}. Type /help."
            )

    # --------------------------------------------------
    # Application lifecycle
    # --------------------------------------------------

    def start(self):
        self.safe_print("=" * 45)
        self.safe_print("       LAN CHAT APPLICATION")
        self.safe_print("=" * 45)
        self.safe_print(f"[*] Your name: {self.name}")

        # Start TCP first: never advertise a port we cannot listen on.
        try:
            self.chat_node.start_server()
        except OSError as error:
            self.safe_print(
                f"[!] Cannot listen on TCP port {self.tcp_port}: {error}\n"
                f"    Is another instance using it? "
                f"Try --port {self.tcp_port + 1}"
            )
            return

        if not self.discovery.start():
            self.chat_node.close()
            return

        self.show_help()
        self.console.start()

        try:
            while True:
                command = self.console.read_line()

                if command is None:          # EOF / Ctrl+C / Ctrl+D
                    break

                self.handle_command(command)

        except (KeyboardInterrupt, SystemExit):
            pass

        finally:
            self.console.stop()
            print("[*] Shutting down application.", flush=True)
            self.chat_node.close()
            self.discovery.stop()
            print("[*] Application stopped.", flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(
        description="LAN Chat & File Sharing"
    )

    parser.add_argument(
        "--name",
        required=True,
        help="Your display name"
    )

    parser.add_argument(
        "--port",
        type=int,
        default=5000,
        help="TCP listening port (default 5000)"
    )

    parser.add_argument(
        "--bcast",
        default="255.255.255.255",
        help="UDP broadcast address "
             "(use 127.255.255.255 to test offline on one machine)"
    )

    parser.add_argument(
        "--downloads",
        default="downloads",
        help="Folder for received files (default downloads/)"
    )

    args = parser.parse_args()

    if not 1 <= args.port <= 65535:
        parser.error("--port must be between 1 and 65535")

    if "|" in args.name or not args.name.strip():
        parser.error("Name must be non-empty and cannot contain '|'")

    app = LANChatApplication(
        name=args.name.strip(),
        tcp_port=args.port,
        broadcast_address=args.bcast,
        downloads_dir=args.downloads
    )

    app.start()
