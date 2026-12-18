# LAN Chat & File Sharing (Command-Line)

Peer-to-peer console chat for a local network, built with the Python socket API only.
Every user runs the same program. It discovers other users with **UDP broadcast**,
chats and sends files over **TCP**, and keeps the input line intact while messages arrive.

| Job | Protocol | Why |   
|---|---|---|
| Discovery and online status | UDP broadcast, port 9999 | Fast and connectionless; losing one packet is fine because another comes 3 s later |
| Chat messages | TCP (one connection per peer) | Reliable and ordered |
| File transfer | TCP (one new connection per file) | Reliable; a separate connection never blocks the chat |

## 1. Requirements

- Python 3.8 or newer (no third-party packages, so `requirements.txt` is empty)
- Windows, Linux or macOS. Use a real terminal (PowerShell, cmd, Windows Terminal,
  VS Code terminal). If the program runs without a terminal (piped input or an IDE "Run" pane),
  it falls back to simple line input.
- **Windows Firewall:** allow Python on *Private networks* the first time you run it,
  otherwise UDP broadcasts and incoming TCP connections are blocked.

## 2. Install

```powershell
git clone https://github.com/tri1354/Project01_Socket.git
cd Project01_Socket
py -m venv .venv
.\.venv\Scripts\Activate.ps1      # Linux/macOS: source .venv/bin/activate
pip install -r requirements.txt   # nothing to install, kept for completeness
```

## 3. Run

**Several computers on the same LAN/Wi-Fi** (each machine):

```powershell
python main.py --name Quan
```

**Several instances on one computer** (one terminal each, different TCP ports):

```powershell
python main.py --name Alice   --port 5001 --bcast 127.255.255.255
python main.py --name Bob     --port 5002 --bcast 127.255.255.255
python main.py --name Charlie --port 5003 --bcast 127.255.255.255
```

| Option | Default | Meaning |
|---|---|---|
| `--name` | (required) | Display name, cannot contain `\|` |
| `--port` | `5000` | TCP port this peer listens on |
| `--bcast` | `255.255.255.255` | Broadcast address. Use `127.255.255.255` for offline tests on one machine |
| `--downloads` | `downloads` | Folder where received files are saved |

## 4. Commands

| Command | Description |
|---|---|
| `/list` | Online users with number, name, IP, TCP port, status, plus `current chat`, `connected` and unread count |
| `/chat <name\|number>` | Open a chat (TCP connection) or switch to it; unread messages are shown |
| `<any text>` | Send a message to the current chat partner |
| `/send <file>` | Send a file to the current partner (runs in the background; chat keeps working) |
| `/leave` | Close the current chat |
| `/status <online\|away>` | Change your status (broadcast via UDP immediately) |
| `/help` | Show all commands |
| `/quit` | Exit (Ctrl+C also works) |

Example:

```text
> /list
========== ONLINE USERS ==========
1. Alice (192.168.1.12) TCP:5000 online  [current chat]
2. Carol (192.168.1.15) TCP:5000 away    [connected, 2 unread]
==================================
> /chat Carol
[*] Switched to Carol - 2 unread:
[Carol] bob, are you there?
[Carol] need the router config
[Bob] yes Carol, here
[-> Carol: slides.pdf 42%] > I'm sending the sl_      <- progress + text being typed
```

## 5. Project structure

```
Project01_Socket/
│
├── main.py
├── README.md
├── requirements.txt
├── .gitignore
│
├── tcp/
│   ├── __init__.py
│   ├── chat_node.py
│   ├── file_transfer.py
│   ├── protocol.py
│   │
│   ├── tcp_client.py          [Archive]
│   └── tcp_server.py          [Archive]
│
├── udp/
│   ├── __init__.py
│   ├── peer_discovery.py
│   │
│   ├── udp_sender.py          [Archive]
│   └── udp_receiver.py        [Archive]
│
├── ui/
│   ├── __init__.py
│   └── console.py
│
└── docs/
    ├── milestone1.md
    ├── milestone2.md
    ├── milestone3.md
    ├── milestone4.md
    ├── milestone5.md
    ├── wireshark.md
    └── on_tap_viet_lai.md
```

```text
main.py                 Application: commands, current partner, histories, unread counts
ui/console.py           Input line that survives incoming messages (manual redraw, option b)
udp/peer_discovery.py   UDP broadcaster, listener, timeout cleanup, /status
tcp/chat_node.py        TCP acceptor, chat connections, receiver threads, file threads
tcp/protocol.py         Framing: MSG / BYE frames, recv_exact(), header lines
tcp/file_transfer.py    FILE header, sending/receiving file bytes, safe file names
tcp/tcp_server.py, tcp/tcp_client.py, udp/udp_sender.py, udp/udp_receiver.py
                        Milestone 1 demos (echo server/client, UDP send/receive)
docs/                   Notes for each milestone, Wireshark guide,
                        on_tap_viet_lai.md (core of each feature in ~10-15 lines, for the oral exam)
```

## 6. Thread model

| Thread | Waits for | Responsibility |
|---|---|---|
| Main | Keyboard | Read keys, run commands, send messages |
| UDP broadcaster | Timer (3 s) or status change | Send `HELLO\|name\|port\|status` |
| UDP listener | UDP packets | Update the online-users list |
| UDP cleanup | Timer (0.5 s) | Remove users not heard from for 10 s |
| TCP acceptor | New connections | Start one receiver thread per connection |
| TCP receiver (one per connection) | That socket | Chat connection: display messages. File connection: save the file |
| File sender (one per `/send`) | - | Send a file without blocking the chat |

Shared data and the locks that protect it:

| Data | Lock |
|---|---|
| Online-users list | `PeerDiscovery.peers_lock` |
| Own status | `PeerDiscovery.status_lock` |
| Chat connections | `ChatNode.connections_lock` |
| Writes on one socket | per-connection `send_lock` |
| Current partner, histories, unread counts | `LANChatApplication.state_lock` |
| The screen | `Console.lock` (only one thread prints at a time) |

## 7. Protocol

**UDP presence** (one datagram every 3 s, to port 9999):

```text
HELLO|<name>|<tcp_port>|<online|away>
```

**TCP.** Every connection starts with one header line ending in `\n`, which tells the
acceptor what kind of connection it is:

```text
Chat:  HELLO|<name>|<tcp_port>\n
       then frames:  MSG|<byte_length>|<utf-8 text>
                     BYE|
File:  FILE|<name>|<tcp_port>|<filename>|<size_in_bytes>\n<raw bytes>
       receiver replies OK\n (saved) or ERR|<reason>\n
```

TCP is a byte stream with no message boundaries, so the receiver reads the header
fields up to `|` and then loops on `recv()` until exactly `<byte_length>` / `<size>` bytes arrive.

## 8. Error handling

| Situation | Behaviour |
|---|---|
| Peer closes the connection or crashes | Notice shown; if it was the current partner, you go back to the main prompt |
| `/chat` to a user who went offline | Error after a 5 s connect timeout, no crash |
| File not found | Error message, nothing sent |
| Transfer interrupted or timed out (30 s with no data) | Receiver deletes the partial `.part` file; both sides show an error |
| Same file name already in `downloads/` | Saved as `name (1).ext` |
| Malicious file name such as `../../x.exe` | Reduced to `x.exe` inside `downloads/` |
| Not enough disk space | Receiver answers `ERR`, sender shows the reason |
| Connection that never sends a header | Closed after 5 s |
| Invalid or oversized frame (message > 64 KB) | Connection closed with a notice |
| Both users `/chat` each other at the same moment | Both sides keep the same single connection |
| TCP port already in use | Clear error with a suggested port |
| Invalid command | Short help message |

## 9. Test cases

Run three instances on one machine (section 3), then:

| # | Steps | Expected |
|---|---|---|
| 1 | Start A, B, C | Each shows the other two coming online within 3 s |
| 2 | Close C's terminal | A and B show `C is now offline` after about 10 s |
| 3 | B: `/status away`, then A: `/list` | B shown as `away` |
| 4 | A: `/chat B`, type messages on both sides | Messages appear on both sides; B automatically chats with A |
| 5 | C: `/chat B`, C sends 2 messages | B shows `New message from C (1 unread)`, then `(2 unread)` |
| 6 | B: `/chat C` | `Switched to C - 2 unread:` followed by the 2 messages |
| 7 | Start typing on A, send a message from B | B's message appears above; A's half-typed text is still there |
| 8 | A: `/send bigfile.zip`, keep chatting | Progress shown in front of the prompt, chat still works, file appears in B's `downloads/` with identical size/hash |
| 9 | Close A in the middle of a big transfer | B: `Receiving ... failed ... Partial file deleted`; no `.part` file left |
| 10 | A: `/send nofile.txt` | `File not found` |
| 11 | A: `/chat 9`, `/chat Nobody`, `/foo` | Error messages, program keeps running |
| 12 | A: `/leave` | B: `A left the chat. Back to the main prompt` |
| 13 | A and C type `/chat` to each other at the same time | Both connected, messages flow both ways |
| 14 | Start a second instance with the same `--port` | `Cannot listen on TCP port ...` |

To verify a received file is identical (PowerShell): `Get-FileHash file` on both machines.

## 10. Troubleshooting

- **No one appears in `/list`:** allow Python through the Windows Firewall (Private network);
  make sure all machines are on the same subnet. Some school or public Wi-Fi networks
  block broadcast and client-to-client traffic; in that case use a phone hotspot.
- **Offline on one machine:** use `--bcast 127.255.255.255`.
- **Strange characters such as `←[K`:** use Windows Terminal / PowerShell on Windows 10+
  (ANSI escape codes are enabled automatically).

See [`docs/`](docs/) for the notes on each milestone and [`docs/wireshark.md`](docs/wireshark.md)
for capturing the UDP broadcast and the TCP three-way handshake.
