"""For a Claude session that runs in a terminal: prints every Signal message the owner sends it, one line each.

usage: python3 -u listen.py     (run it with Claude Code's Monitor tool; relay.py fills the inbox, only from the owner's number)
Messages that came in while nobody listened are printed first. The position is kept in terminal.pos, so nothing is read twice."""
import json, os, sys, time

HERE = os.path.dirname(os.path.abspath(__file__))
INBOX, POS, ALIVE = (os.path.join(HERE, n) for n in ("terminal.jsonl", "terminal.pos", "terminal.alive"))
try:
    pos = int(open(POS).read())
except (OSError, ValueError):
    pos = 0
beat = 0.0
while True:
    if time.time() - beat > 20:
        open(ALIVE, "w").close(); beat = time.time()
    try:
        size = os.path.getsize(INBOX)
    except OSError:
        size = 0
    if size < pos:
        pos = 0
    if size > pos:
        with open(INBOX, "rb") as f:
            f.seek(pos); data = f.read()
        end = data.rfind(b"\n") + 1                             # only complete lines
        for line in data[:end].decode("utf-8", "replace").splitlines():
            try:
                m = json.loads(line)
            except ValueError:
                continue
            print("SIGNAL " + json.dumps(m, ensure_ascii=False), flush=True)
        pos += end
        with open(POS + ".tmp", "w") as f:
            f.write(str(pos))
        os.replace(POS + ".tmp", POS)
        if "--once" in sys.argv and end:                       # ends with the first message: wakes a session that waits for a background command
            sys.exit()
    time.sleep(1)
