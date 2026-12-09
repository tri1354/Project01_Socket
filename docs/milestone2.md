# Milestone 2 - UDP discovery, online list, /list, /status

## 1. How to run and test

### Activate environment and terminal

- Make sure you're at root directory (...\Project01_Socket)
- Create virtual environment `py -m venv .venv`
- Activate it `.\.venv\Scripts\Activate.ps1`
- Press `Ctrl + Shift + P`
    - Search for `Python: Select Interpreter`
    - Choose Python that's in `.venv`

### Test

- Open 3 terminals and run in each 3:
    - Terminal 1: `python udp/peer_discovery.py --name Alice --tcp-port 5001 --bcast 127.255.255.255`
    - Terminal 2: `python udp/peer_discovery.py --name Bob --tcp-port 5002 --bcast 127.255.255.255`
    - Terminal 3: `python udp/peer_discovery.py --name Charlie --tcp-port 5003 --bcast 127.255.255.255`
- Test all the commands
- Done!