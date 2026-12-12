# Milestone 3 - TCP chat with /chat, /leave, framing, threads (select/poll)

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
    - Terminal 1: `python main.py --name Alice --port 5001 --bcast 127.255.255.255`
    - Terminal 2: `python main.py --name Bob --port 5002 --bcast 127.255.255.255`
    - Terminal 3: `python main.py --name Charlie --port 5003 --bcast 127.255.255.255`
- Test all the commands (more test cases following Milestone 4 & 5)
- All test cases will be in the final version of [`README.md`](../README.md)
- Done!