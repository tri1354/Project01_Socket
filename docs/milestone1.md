
# Milestone 1 - TCP echo client/server; UDP send/receive test

## 1. TCP echo client/server

### Server

- File: [tcp_server.py](../tcp/tcp_server.py)
- Implementations:
    - Create socket with [`socket()`](../tcp/tcp_server.py#L40-L44)
    - Bind socket to IP & port number with [`bind()`](../tcp/tcp_server.py#L54-L55)
    - Listen for clients's connections with [`listen()`](../tcp/tcp_server.py#L57-L58)
    - Accept client's connection with [`accept()`](../tcp/tcp_server.py#L68-L69)
    - Handle client with [`handle_client(conn, addr)`](../tcp/tcp_server.py#L71-L72), in which server receive the message from client ([`recv()`](../tcp/tcp_server.py#L18-L19)) and echo it back ([`sendall()`](../tcp/tcp_server.py#L31-L32))

### Client

- File: [tcp_client.py](../tcp/tcp_client.py)
- Implementations:
    - Create socket with [`socket()`](../tcp/tcp_client.py#L29-L33)
    - Connect to server with [`connect()`](../tcp/tcp_client.py#L42-L43)
    - Once the server accept the client's connection:
        - Start sending messages to server with [`input()`](../tcp/tcp_client.py#L49-L50) & [`sendall()`](../tcp/tcp_client.py#L61-L62)
        - Receive echoed response with [`receive_response()`](../tcp/tcp_client.py#L64-L65)

## 2. UDP send/receive test

### Receiver

- File: [udp_receiver.py](../udp/udp_receiver.py)
- Implementations:
    - Create socket with [`socket()`](../udp/udp_receiver.py#L12-L16)
    - Bind socket to IP & port number with [`bind()`](../udp/udp_receiver.py#L19-L20)
    - Receive message (datagram) from sender with [`recvfrom()`](../udp/udp_receiver.py#L30-L31)

### Sender

- File: [udp_sender.py](../udp/udp_sender.py)
- Implementations:
    - Create socket with [`socket()`](../udp/udp_sender.py#L11-L15)
    - Start sending messages to receiver with [`input()`](../udp/udp_sender.py#L25-L26) & [`sendto()`](../udp/udp_sender.py#L37-L41)

## 3. Note

- UDP receiver & sender at their simplest (receiver can only receive & sender can only send)
- No protocols yet (as this milestone doesn't need them)