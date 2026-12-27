# Running the Kippa terminal on a Mac

Two routes. The first needs no Terminal at all.

---

## Route A — no Terminal (recommended)

### 1. Install Python 3.10 or newer

Download from **https://www.python.org/downloads/** and run the installer.
Nothing else to configure. (If you already have it, skip this.)

### 2. Get the code with GitHub Desktop

Install **https://desktop.github.com/**, sign in with the GitHub account that
can see `BellwetherHoldings/Kippa-oil-`, then:

**File → Clone repository → BellwetherHoldings/Kippa-oil-** → Clone.

> **Use GitHub Desktop, not "Download ZIP".** A ZIP strips the execute bit off
> `Start-Kippa-Mac.command` and double-clicking it then does nothing. Cloning
> keeps it.

Note the trailing hyphen in the repository name — `Kippa-oil-` — it is part of
the name.

### 3. Double-click `Start-Kippa-Mac.command`

In Finder, open the cloned folder and double-click it.

**The first time, macOS will refuse to open it.** That is Gatekeeper, not a
fault. Do this once:

- **Right-click** (or Control-click) the file → **Open** → **Open** again in
  the dialog.

From then on a normal double-click works.

### What you will see

A Terminal window opens by itself and prints:

```
Kippa terminal
==============

Opening your browser. Keep THIS window open while you use the screen.
It pulls fresh data by itself every 30 minutes, so you can leave it open.
The top of the screen always says when the data was last refreshed.
Close this window (or press Control-C) to stop it.

Kippa terminal → http://127.0.0.1:8787/
Local only; read-only; cannot place orders.
```

Your browser opens at that address. **Keep the small black window open** — it
is the program. Closing it stops the screen.

**The first run takes a minute or two** while it installs what it needs. After
that it starts in a couple of seconds.

---

## Route B — using Terminal

If you would rather type it. Open **Terminal** (Spotlight → "Terminal"):

```bash
git clone https://github.com/BellwetherHoldings/Kippa-oil-.git
cd Kippa-oil-
pip3 install -r requirements.txt
python3 src/cli/oil.py terminal serve
```

Then open **http://127.0.0.1:8787/**. Press **Control-C** in Terminal to stop.

Afterwards, to start it again:

```bash
cd Kippa-oil-
python3 src/cli/oil.py terminal serve
```

To get the latest changes:

```bash
cd Kippa-oil-
git pull
```

---

## Optional: your EIA key

Everything works without it — the platform falls back to keyless public
endpoints, verified on every run. The key only buys better rate limits.

If you want to use it:

```bash
cp .env.example .env
```

Open `.env` in TextEdit and put your key after `EIA_API_KEY=`.

`.env` is gitignored, so it is never committed or pushed. **Do not paste a key
into a chat, an issue, or any file other than `.env`.**

---

## Other things you can open

| Address | What it is |
|---|---|
| `http://127.0.0.1:8787/` | the full screen |
| `http://127.0.0.1:8787/d/positioning` | one domain, on its own — good for a second monitor |
| `http://127.0.0.1:8787/d/geopolitical` | same, for geopolitical |

Domains available: `overall`, `geopolitical`, `supply_chain`, `refineries`,
`macro`, `positioning`, `history`.

---

## If something goes wrong

**"Python 3.10 or newer is not installed."** — install it from python.org and
double-click again.

**Double-click opens the file in an EDITOR instead of running it.** — this
happens in practice, not just in theory. Either the execute bit is missing, or
`.command` files on this Mac are associated with a text editor. Close the
editor window with **Cmd+W → Don't Save** first; if the title said "Edited",
open GitHub Desktop and **right-click the file → Discard Changes** before
anything else, or you will be running a modified script.

Then, once, in Terminal:

```bash
cd ~/Documents/GitHub/Kippa-oil-
chmod +x Start-Kippa-Mac.command
```

If it still opens in an editor afterwards, it is the file association:
right-click the file → **Open With → Terminal**, and tick **Always Open With**.

**`ModuleNotFoundError: No module named 'fastapi'`** — the dependencies were
never installed. The starter does this automatically on first run, but running
the server directly does not:

```bash
pip3 install -r requirements.txt
```

**`error: externally-managed-environment`** from pip — this Mac's Python does
not allow installing into itself. Use a virtual environment inside the project
folder, which is the safe fix:

```bash
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
.venv/bin/python src/cli/oil.py terminal serve
```

With a venv, that last line replaces `python3 src/cli/oil.py terminal serve`
every time.

**"The install failed."** — check the internet connection and try again; it
needs to reach PyPI once.

**Browser says it cannot connect.** — the black window has to stay open. If it
closed, double-click the starter again.

**The screen looks stale.** — the top line tells you when it last refreshed and
when it will next. It refreshes every 30 minutes; the Refresh button re-reads
immediately.
