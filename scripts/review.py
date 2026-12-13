"""Host terminal for the two private VM approval queues."""

import curses
import json
import os
import subprocess
import sys
import textwrap
import time

TABS = ("pending", "approved", "denied")
ACTIONS = {
    "a": ("pending", "approve"),
    "d": ("pending", "reject"),
    "r": ("approved", "revoke"),
    "u": ("denied", "restore"),
}


def clean(value):
    return "".join(c if c.isprintable() else " " for c in str(value))


def rpc(command, request):
    result = subprocess.run(
        command, input=json.dumps(request), text=True, capture_output=True, timeout=45
    )
    if result.returncode:
        raise ValueError(clean(result.stderr[-300:]) or "Connection failed. Run make remote.")
    return json.loads(result.stdout)


def render_details(row, width):
    details = row["details"]
    lines = []
    for field, value in details.items():
        if field in ("hosts", "arguments", "changes"):
            lines.append(field.capitalize())
            lines.extend(
                "  " + (item if isinstance(item, str) else json.dumps(item)) for item in value
            )
        elif isinstance(value, dict):
            lines.append(field.capitalize())
            lines.extend(json.dumps(value, indent=2).splitlines()[1:-1] or ["  Awaiting review"])
        else:
            lines.append(f"{field:<14} {value}")
    result = []
    for line in lines:
        result.extend(textwrap.wrap(line, max(1, width), replace_whitespace=False) or [""])
    return result


def panel(screen, call, network):
    try:
        curses.curs_set(0)
    except curses.error:
        pass
    screen.keypad(True)
    screen.timeout(300)
    tab = index = offset = 0
    query = notice = ""
    rows = []
    selected = confirm = None
    expanded = search = yes = False
    refresh = 0
    while True:
        if not confirm and time.monotonic() >= refresh:
            try:
                rows = call({"action": "list"})
                if notice.startswith("Offline"):
                    notice = ""
            except (ValueError, OSError, subprocess.TimeoutExpired) as exc:
                rows = []
                notice = "Offline " + clean(exc)
            refresh = time.monotonic() + 5
        choices = [
            r
            for r in rows
            if r["status"] == TABS[tab] and query.lower() in (r["title"] + " " + r["id"]).lower()
        ]
        index = next(
            (i for i, r in enumerate(choices) if r["id"] == selected),
            max(0, min(index, len(choices) - 1)),
        )
        row = choices[index] if choices else None
        if row and row["id"] != selected:
            offset = 0
        selected = row["id"] if row else None
        h, w = screen.getmaxyx()
        screen.erase()

        def put(y, text, attr=0):
            if 0 <= y < h and w > 1:
                try:
                    screen.addnstr(y, 0, clean(text), w - 1, attr)
                except curses.error:
                    pass

        put(
            0,
            ("Internet access" if network else "Docker approvals")
            + "   "
            + "  ".join(("[" + v + "]" if i == tab else v) for i, v in enumerate(TABS)),
            curses.A_BOLD,
        )
        put(1, f"{len(choices)} requests   /{query}" + ("_" if search else ""))
        height = 0 if expanded else max(1, min(8, h // 3))
        start = max(0, index - height + 1)
        for i, r in enumerate(choices[start : start + height]):
            count = r["details"].get("attempts")
            suffix = f"    {count} attempts" if count else ""
            put(
                2 + i,
                ("> " if r == row else "  ") + r["title"] + suffix,
                curses.A_REVERSE if r == row else 0,
            )
        if not row:
            put(2, "No matching requests")
        if row:
            label = row["title"] if network else row["title"] + "   " + row["id"][:12]
            put(2 + height, label, curses.A_BOLD)
            lines = render_details(row, w - 2)
            space = max(1, h - height - 6)
            offset = min(offset, max(0, len(lines) - space))
            for i, line in enumerate(lines[offset : offset + space]):
                put(3 + height + i, line)
        put(h - 3, notice)
        put(
            h - 2,
            "Arrows select/tab  Enter details  PgUp/PgDn scroll  / search  F5 refresh  Q quit",
        )
        put(h - 1, ("A approve   D deny", "R revoke", "U return to pending")[tab])
        if confirm:
            put(h - 2, confirm.upper() + " " + row["title"] + "?", curses.A_BOLD)
            put(
                h - 1,
                (" [Yes]   No " if yes else "  Yes   [No]") + "  Left/Right  Enter  Esc cancel",
                curses.A_REVERSE,
            )
        if h < 10 or w < 32:
            put(0, "Resize terminal or Q to quit")
        screen.refresh()
        k = screen.getch()
        if k == -1:
            continue
        char = chr(k).lower() if 32 <= k < 127 else ""
        enter = k in (10, 13, curses.KEY_ENTER)
        if h < 10 or w < 32:
            if char == "q":
                return
            continue
        if search:
            if enter or k == 27:
                search = False
                if k == 27:
                    query = ""
            elif k in (127, 8, curses.KEY_BACKSPACE):
                query = query[:-1]
            elif char:
                query += char
            selected = None
            index = 0
            continue
        if char == "q":
            return
        if k in (curses.KEY_NPAGE, curses.KEY_PPAGE) and row:
            offset = max(0, offset + (space if k == curses.KEY_NPAGE else -space))
            continue
        try:
            if confirm:
                if k in (curses.KEY_LEFT, curses.KEY_RIGHT):
                    yes = not yes
                if enter or k == 27:
                    action = confirm
                    confirm = None
                    if enter and yes:
                        notice = call(dict(action=action, id=row["id"], version=row["version"]))[
                            "result"
                        ]
                        expanded = False
                        offset = 0
                    refresh = 0
                continue
            if k in (curses.KEY_LEFT, curses.KEY_RIGHT):
                tab = (tab + (1 if k == curses.KEY_RIGHT else -1)) % 3
                selected = None
                expanded = False
                index = offset = 0
            elif k in (curses.KEY_UP, curses.KEY_DOWN) and row:
                index = max(0, min(len(choices) - 1, index + (1 if k == curses.KEY_DOWN else -1)))
                selected = None
            elif k == 27:
                expanded = False
                query = ""
                offset = 0
            elif k == curses.KEY_F5:
                refresh = 0
            elif char == "/":
                search = True
                query = ""
            elif row and (enter or char in ACTIONS):
                if not enter and ACTIONS[char][0] != row["status"]:
                    continue
                if not network and (enter or char == "a") and row["status"] == "pending":
                    row.update(call(dict(action="review", id=row["id"], version=row["version"])))
                expanded = not expanded if enter else True
                offset = 0
                if not enter:
                    confirm = ACTIONS[char][1]
                    yes = False
        except (ValueError, OSError, subprocess.TimeoutExpired) as exc:
            notice = clean(exc)
            confirm = None
            refresh = 0


def main(action, command):
    def call(req):
        return rpc(command, req)

    network = action.startswith("proxy-")
    if (
        action in ("approvals", "proxy-requests")
        and os.getenv("PLAIN") != "1"
        and sys.stdin.isatty()
        and sys.stdout.isatty()
        and os.getenv("TERM", "dumb") != "dumb"
    ):
        curses.wrapper(panel, call, network)
        return
    if action == "proxy-audit":
        for event in call({"action": "audit"}):
            print(*event)
        return
    rows = call({"action": "list"})
    if action in ("approvals", "proxy-requests", "proxy-allowed"):
        for row in rows:
            if row["status"] == ("approved" if action == "proxy-allowed" else "pending"):
                print(row["id"], clean(row["title"]) if not network else row["details"]["attempts"])
        return
    domain = os.getenv("DOMAIN", "").lower()
    row = next((r for r in rows if r["id"] == domain), None)
    if not row:
        sys.exit("Supply DOMAIN= with a listed registrable domain")
    verb = action.split("-")[1]
    if input(f"{verb.title()} {domain} and all subdomains? [y/N] ").lower() == "y":
        print(call(dict(action=verb, id=domain, version=row["version"]))["result"])


if __name__ == "__main__":
    try:
        main(sys.argv[1], sys.argv[2:])
    except (ValueError, OSError, curses.error, subprocess.TimeoutExpired) as exc:
        sys.exit(clean(exc))
    except KeyboardInterrupt:
        sys.exit(130)
