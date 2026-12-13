# Milestone 1 - TCP echo client/server; UDP send/receive test

## 1. TCP echo client/server

### Server ([tcp_server.py](../tcp/tcp_server.py))

`socket()` -> `bind()` -> `listen()` -> `accept()` -> `recv()` / `sendall()`

- `start_server()`: creates the socket, binds to `0.0.0.0:5000`, listens, accepts clients one by one
- `handle_client(conn, addr)`: receives data and echoes it back until the client disconnects

### Client ([tcp_client.py](../tcp/tcp_client.py))

`socket()` -> `connect()` -> `sendall()` / `recv()` -> `close()`

- `start_client()`: connects, reads a line with `input()`, sends it with `sendall()`
- `receive_response()`: loops on `recv()` until a whole line (ending in `\n`) has arrived

## 2. UDP send/receive test

### Receiver ([udp_receiver.py](../udp/udp_receiver.py))

`socket()` -> `bind()` -> `recvfrom()` (no `listen()` / `accept()` in UDP)

### Sender ([udp_sender.py](../udp/udp_sender.py))

`socket()` -> `sendto()` (no connection, no handshake)

## 3. Run

```powershell
python tcp/tcp_server.py      # terminal 1
python tcp/tcp_client.py      # terminal 2
python udp/udp_receiver.py    # terminal 3
python udp/udp_sender.py      # terminal 4
```

## 4. Note

- UDP receiver & sender at their simplest (receiver can only receive & sender can only send)
- No protocols yet (as this milestone doesn't need them)
