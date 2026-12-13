"""Type a single reviewed line using VirtualBox keyboard events, without Enter."""

import subprocess
import sys
import time


def keys(layout):
    if layout not in ("at", "de", "us"):
        raise ValueError("Choose VM_PASTE_LAYOUT=us, at or de")
    table = {" ": [0x39, 0xB9]}

    def row(start, plain, shifted):
        for code, (normal, upper) in enumerate(zip(plain, shifted, strict=True), start):
            table[normal] = [code, code + 128]
            table[upper] = [0x2A, code, code + 128, 0xAA]

    row(0x1E, "asdfghjkl", "ASDFGHJKL")
    if layout == "us":
        row(2, "1234567890-=", "!@#$%^&*()_+")
        row(0x10, "qwertyuiop[]", "QWERTYUIOP{}")
        row(0x27, ";'`", ':"~')
        row(0x2B, "\\zxcvbnm,./", "|ZXCVBNM<>?")
    else:
        row(2, "1234567890ß", '!"§$%&/()=?')
        row(0x10, "qwertzuiopü+", "QWERTZUIOPÜ*")
        row(0x27, "öä", "ÖÄ")
        row(0x2B, "#yxcvbnm,.-", "'YXCVBNM;:_")
        row(0x56, "<", ">")
        for char, code in zip("@{[]}\\~|", (16, 8, 9, 10, 11, 12, 27, 86), strict=True):
            table[char] = [0xE0, 0x38, code, code + 128, 0xE0, 0xB8]
    return table


def send(machine, layout, text):
    table = keys(layout)
    if not text or len(text) > 512 or any(char not in table for char in text):
        raise ValueError("Use one supported line of 1–512 characters. Nothing sent.")
    for start in range(0, len(text), 8):
        codes = [f"{code:02x}" for char in text[start : start + 8] for code in table[char]]
        subprocess.run(
            ["VBoxManage", "controlvm", machine, "keyboardputscancode", *codes], check=True
        )
        time.sleep(0.08)


if __name__ == "__main__":
    # Readline keeps bracketed multiline pastes together for validation.
    import readline

    readline.parse_and_bind("set enable-bracketed-paste on")
    try:
        line = input(f"Paste one non-secret line for the {sys.argv[2]} console, then press Enter: ")
        send(sys.argv[1], sys.argv[2], line)
    except (KeyboardInterrupt, EOFError):
        sys.exit("Cancelled")
    except ValueError as exc:
        sys.exit(str(exc))
