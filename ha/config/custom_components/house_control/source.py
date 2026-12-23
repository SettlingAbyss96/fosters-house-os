"""The house's own code, found by what it runs: the packages as they sit in /config, comments
included, cut into the automation, script, helper or template each piece belongs to. The comments are
why this reads the files and doesn't ask Home Assistant, which only keeps the settings. Nothing here
writes, and secrets.yaml isn't one of the files."""

from __future__ import annotations

import pathlib
import re
from dataclasses import dataclass

# one part of a long one, about 1,800 tokens
PART = 6000
HEADER = 1500


@dataclass(slots=True)
class Block:
    """One item of a package: automation "wake_up", input_boolean "guest_mode", a template block"""
    section: str
    keys: tuple[str, ...]
    file: str
    text: str


def header(text: str) -> str:
    """The comment a file opens with, which says what it's about"""
    lines = []
    for line in text.split("\n"):
        if not line.startswith("#"):
            break
        lines.append(line.lstrip("# "))
    return " ".join(x for x in lines if x)


def cut(text: str, file: str, section: str = "") -> list[Block]:
    """A package's items. With a section, the whole file is that section's list (automations.yaml)"""
    pad = "" if section else "  "
    item = re.compile(rf"{pad}(?:- |([A-Za-z_]\w*):)")
    out: list[Block] = []
    now: list[str] = []
    waiting: list[str] = []     # comments, which belong to whatever comes next

    def done() -> None:
        body = "\n".join(now).rstrip()
        now.clear()
        if not body.strip():
            return
        first = next(l for l in body.split("\n") if l.strip() and not l.strip().startswith("#"))
        named = item.match(first)
        if named and named[1]:
            keys = (named[1],)
        elif section_now == "automation":
            keys = tuple(re.findall(rf"^{pad}(?:- |  )id: [\"']?([\w.-]+)", body, re.M)[:1])
        else:
            keys = tuple(re.findall(r"unique_id: [\"']?([\w.-]+)", body))
        out.append(Block(section_now, keys, file, body))

    section_now = section
    for line in text.split("\n"):
        top = None if section else re.match(r"([a-z_]+):", line)
        if top:
            done()
            waiting.clear()
            section_now = top[1]
        elif re.match(rf"{pad}#", line):
            waiting.append(line)
        elif section_now and item.match(line):
            done()
            now.extend([*waiting, line])
            waiting.clear()
        elif now and (line.startswith(pad + " ") or not line.strip()):
            now.extend([*waiting, line])
            waiting.clear()
    done()
    return out


def load(config: pathlib.Path) -> tuple[list[Block], dict[str, str]]:
    """Every block in /config, and what each file says it's about"""
    blocks, about = [], {}
    for f in sorted((config / "packages").glob("*.yaml")):
        text = f.read_text(encoding="utf-8", errors="replace")
        blocks += cut(text, f.name)
        about[f.name] = header(text)
    ui = config / "automations.yaml"
    if ui.is_file():
        blocks += cut(ui.read_text(encoding="utf-8", errors="replace"), ui.name, "automation")
    return blocks, about


def part(text: str, n: int) -> tuple[str, int]:
    """Part n of a long text, split at line ends, and how many there are"""
    parts, now = [], ""
    for line in text.split("\n"):
        if now and len(now) + len(line) > PART:
            parts.append(now)
            now = ""
        now += line + "\n"
    parts.append(now)
    return parts[min(max(n, 1), len(parts)) - 1].rstrip(), len(parts)
