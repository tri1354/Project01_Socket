# Wireshark screenshots (deliverable)

Two screenshots are required: **UDP broadcast packets** and the **TCP three-way handshake**.
Capture them on **two real computers** on the same Wi-Fi/LAN. That is the most convincing setup, and
the broadcast address is then a real one (for example `192.168.1.255` or `255.255.255.255`).

## 1. Set up

1. Computer A: `python main.py --name Alice`. Computer B: `python main.py --name Bob`.
2. Open Wireshark on A and pick the Wi-Fi/Ethernet interface (the one with traffic in its graph).
   - Testing on one machine instead? Pick the **Adapter for loopback traffic capture**
     (Npcap loopback, installed with Wireshark on Windows) and run with `--bcast 127.255.255.255`.
3. Start the capture.

## 2. UDP broadcast

Display filter:

```text
udp.port == 9999
```

What to show and explain in the report:

- Packets every **3 seconds** from each peer (look at the *Time* column).
- Destination IP is the broadcast address (`255.255.255.255` or `x.x.x.255`), destination port 9999.
- Destination MAC is `ff:ff:ff:ff:ff:ff` (Ethernet broadcast) in the *Ethernet II* layer.
- Payload (bottom pane): `HELLO|Bob|5000|online`. Run `/status away` and show that the next packet says `away`
  and is sent immediately, not after 3 s.
- UDP header is only 8 bytes: source port, destination port, length, checksum. There is no handshake and no ACK.

## 3. TCP three-way handshake

On Alice type `/chat Bob`, then use the display filter:

```text
tcp.port == 5000 && tcp.flags.syn == 1
```

to find the start, then remove `&& tcp.flags.syn == 1` to see the whole conversation
(or right-click a packet -> *Follow -> TCP Stream*).

What to show and explain:

| # | Direction | Flags | Meaning |
|---|---|---|---|
| 1 | Alice -> Bob:5000 | `SYN`, Seq = x | Alice asks to open a connection (`connect()`) |
| 2 | Bob -> Alice | `SYN, ACK`, Seq = y, Ack = x+1 | Bob's `listen()` socket accepts |
| 3 | Alice -> Bob | `ACK`, Ack = y+1 | Connection established; Bob's `accept()` returns |
| 4 | Alice -> Bob | `PSH, ACK` | Our first bytes: `HELLO|Alice|5000\n` |
| 5+ | both | `PSH, ACK` | Frames such as `MSG|5|hello` |
| end | both | `FIN, ACK` | `/leave` sends `BYE|`, then the socket is closed |

Tip: in *Edit -> Preferences -> Protocols -> TCP* untick *Relative sequence numbers* if you want
to show the real random initial sequence numbers.

## 4. Optional extra screenshot: file transfer

Run `/send` with a file of a few MB. Use *Follow TCP Stream* on the new connection to show:

- it is a **separate** TCP connection with its own handshake (different client port),
- the first line `FILE|Alice|5000|slides.pdf|2516582`,
- many full-size segments and ACKs, then `OK` from the receiver, then FIN.
