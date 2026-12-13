# Milestone 4 - Typing-while-receiving UI; file transfer with progress

## 1. Typing while messages arrive

- File: [ui/console.py](../ui/console.py) (option b: manual redraw, no extra library)
- The main thread reads **one key at a time** (`msvcrt.getwch()` on Windows,
  cbreak mode + `os.read()` on Linux/macOS) and keeps the typed text in `buffer`.
- Every thread prints through `Console.print()`, which, under `Console.lock`:
    1. erases the input line: `\r` + `\033[K`
    2. prints the message + newline
    3. redraws `"> " + buffer` (half-typed text is not lost)
- `Console.set_status()` shows file progress in front of the prompt, updated in place:
  `[-> Bob: slides.pdf 42%] > hello wor`
- Long input scrolls horizontally so it always stays on one screen line.
- Without a real terminal (piped input, IDE run pane) the console falls back to line input.

## 2. Unread messages and switching partners

- File: [main.py](../main.py)
- `state_lock` protects `current_peer_key`, `histories` and `unread`.
- A message from the current partner is printed at once; from anyone else it is stored
  and announced: `[*] New message from Carol (2 unread)`.
- `/chat Carol` switches the partner and prints the unread messages.
- If someone opens a chat with you while you have no partner, they become your partner.

## 3. File transfer

- Files: [tcp/file_transfer.py](../tcp/file_transfer.py), [tcp/chat_node.py](../tcp/chat_node.py)
- `/send <file>` starts a **file sender thread** which opens a **new TCP connection**
  (allowed by the 09/11/2026 update: "TCP receiver (one per connection)"):

```text
FILE|<name>|<tcp_port>|<filename>|<size>\n   then exactly <size> raw bytes
receiver -> OK\n   or   ERR|<reason>\n
```

- The acceptor reads the first line: `HELLO` = chat connection, `FILE` = file connection.
- The receiver writes to `downloads/<name>.part`, renames it when complete, and deletes it on any error.
- Received file names are sanitised (`../../x` -> `x`, Windows-invalid characters -> `_`),
  and duplicates become `name (1).ext`.

## 4. Test

```powershell
python main.py --name Alice --port 5001 --bcast 127.255.255.255
python main.py --name Bob   --port 5002 --bcast 127.255.255.255
```

- Alice: `/chat Bob`, start typing slowly; Bob sends a message -> Alice's text stays.
- Alice: `/send <some big file>` and keep chatting -> progress in the prompt, file in Bob's `downloads/`.
