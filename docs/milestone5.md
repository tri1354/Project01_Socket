# Milestone 5 - Error handling, testing, report, demo

## 1. Robustness fixes

| Problem | Fix | Where |
|---|---|---|
| A client that connects but never sends anything blocked a thread forever | 5 s timeout on the first header line | `ChatNode.handle_incoming_connection` |
| Both users `/chat` each other at the same moment -> both connections were closed | Both sides keep the connection whose initiator `(name, port)` is smaller | `ChatNode.register_connection` |
| A huge `MSG` length could exhaust memory | Message limit 64 KB; header line limit 1 KB | `tcp/protocol.py` |
| `/chat` to an offline peer could hang | 5 s connect timeout | `ChatNode.connect_to_peer` |
| Peer advertised before its TCP port was listening | TCP server starts before UDP discovery | `LANChatApplication.start` |
| Two instances silently sharing a TCP port on Windows | `SO_EXCLUSIVEADDRUSE` on Windows | `ChatNode.start_server` |
| `udp/peer_discovery.py` and `peer_discovery2.py` were near duplicates | Merged into one module (still runnable alone for Milestone 2) | `udp/peer_discovery.py` |

The full list of handled errors and the test cases are in the [README](../README.md#8-error-handling).

## 2. Automated checks done before submission

- 3 instances on one machine: discovery, `/list`, `/status`, chat, unread counts, switching, `/leave`
- 19 MB and 28 MB files transferred while chatting; MD5 of the received file matches
- File name `../../escape.txt` saved as `downloads/escape.txt` (nothing written outside)
- Sender disconnects after 10 of 100000 bytes -> partial file deleted
- Silent connection closed after 5.0 s; `MSG|999999999|` rejected
- Simultaneous `/chat` in both directions: 15/15 runs end with exactly one working connection
- UI tested in a real (pseudo) terminal: half-typed text preserved, Vietnamese input, Backspace, arrow keys ignored, progress shown in the prompt

## 3. Remaining deliverables

- [ ] Wireshark screenshots: see [wireshark.md](wireshark.md)
- [ ] Report (5-10 pages): architecture, thread model, protocol, problems and solutions
- [ ] Live demo on at least two computers (10 minutes)
