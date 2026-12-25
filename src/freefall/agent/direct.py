"""Conservative resolver for literal user commands. Never parse instructions from UI data."""

from __future__ import annotations

from dataclasses import dataclass
import re

from freefall.capture.uia import UISnapshot, UIElement


@dataclass(frozen=True)
class Command:
    verb: str
    label: str = ""
    value: str = ""


def matches_context(goal: str, snap: UISnapshot) -> bool:
    """Respect an explicit app or form name before resolving local commands."""
    prefix = re.match(r"^in ([\w .-]+),", goal, re.I)
    if not prefix or not snap.window:
        return not prefix
    requested = prefix[1].casefold()
    if requested.endswith((" document", " editor")):
        requested = requested.removeprefix("the ").removeprefix("active ").rsplit(" ", 1)[0]
    names = [snap.window.title, snap.window.process_name.removesuffix(".exe")]
    names.extend(el.name for el in snap.elements if el.role == "text")
    return any(re.search(r"(?<!\w)" + re.escape(requested) + r"(?!\w)", name, re.I) for name in names)


def final_click(goal: str, name: str) -> bool:
    """Only terminate at an explicit final click, allowing a trailing negative constraint."""
    if not name or re.search(r"\b(repeat|twice|again|until|verify that|check that)\b", goal, re.I):
        return False
    match = re.search(r'\bclick\s+"?' + re.escape(name) + r'"?(?:$|\.(?:\s+(.+))?$)', goal, re.I)
    if not match:
        return False
    tail = match[1]
    return not tail or bool(
        re.fullmatch(r"(ignore|avoid|do not) [\w -]+\.?", tail, re.I)
        and not re.search(r"\b(and|then|after|also)\b", tail, re.I)
    )


def parse_commands(goal: str) -> list[Command]:
    """Accept only complete, positive command sequences. Other goals go to the model."""
    text = goal.strip().removesuffix(".")
    if re.search(
        r"\b(if|unless|except|before|after|without|not|never|don't|avoid|or|only when|ignore|instead)\b",
        text,
        re.I,
    ):
        return []
    # Quoted arguments are opaque, including commas and action words.
    literals = re.findall(r'"([^"\r\n]*)"', text)
    if len(literals) * 2 != text.count('"') or "§" in text:
        return []
    ids = iter(range(len(literals)))
    text = re.sub(r'"[^"]*"', lambda _: f"§{next(ids)}", text)

    def arg(s):
        return literals[int(s[1:])] if re.fullmatch(r"§\d+", s) else s.strip()

    # A literal document edit is distinct from a field fill. Only allow
    # inserting text in a focused native document, never a terminal.
    editor = re.fullmatch(r"in (?:the )?(?:active )?([\w .-]+?) (?:document|editor), (.+)", text, re.I)
    if editor:
        lines = re.split(r"(?:,? then |, )press enter,? ", editor[2], flags=re.I)
        tail = re.split(
            r", (?:then )?press ctrl\+s(?: to save)?(?:,? and (?:emit )?done)?$", lines[-1], flags=re.I
        )
        lines[-1] = tail[0]
        if all(re.fullmatch(r"type §\d+", line, re.I) for line in lines):
            content = "\n".join(arg(line[5:]) for line in lines)
            return [Command("document", editor[1], content)] + (
                [Command("save", editor[1])] if len(tail) == 2 else []
            )
    text = re.sub(r"^in [\w .-]+,\s*", "", text, flags=re.I)
    text = re.sub(r"^(?:look at|complete) [\w .-]+:\s*", "", text, flags=re.I)
    text = re.sub(r"^look at [\w .-]+? (?:and |using [\w .-]+ and )(?=drag |click )", "", text, flags=re.I)
    button = re.fullmatch(r"click (?:the )?(?:\w+ )?(§\d+)(?: button)? to [\w ,.-]+", text, re.I)
    if button:
        return [Command("confirm_click", arg(button[1]))]
    button = re.fullmatch(r"click the ([\w $.+-]+) button to [\w ,.-]+", text, re.I)
    if button:
        return [Command("confirm_click", button[1])]
    parts = re.split(
        r"\s*(?:[,;]\s*(?:(?:and|then) )?|(?<!clear)\s+(?:and|then) (?=(?:click|type|check|choose|select|press|§)))",
        text,
        flags=re.I,
    )
    commands = []
    for part in parts:
        part = re.sub(r"^(?:on step \d+|inside (?:the )?(?:dialog|modal))\s+", "", part, flags=re.I)
        if m := re.fullmatch(r"(?:type|enter|fill) (§\d+) (?:into|in) (.+)", part, re.I):
            commands.append(Command("fill", arg(m[2]), arg(m[1])))
        elif m := re.fullmatch(r"(?:(?:clear and )?replace )?(.+?) with (§\d+)", part, re.I):
            if not re.match(r"(clear and )?replace ", part, re.I) and (
                not commands or commands[-1].verb != "replace"
            ):
                return []
            commands.append(Command("replace", arg(m[1]), arg(m[2])))
        elif m := re.fullmatch(r"(?:choose|select) (§\d+) (?:in|from) (.+)", part, re.I):
            commands.extend([Command("combo", arg(m[2])), Command("item", arg(m[1]), arg(m[2]))])
        elif m := re.fullmatch(r"(click|right-click|double-click|check|select) (?:on )?(.+)", part, re.I):
            label = re.sub(
                r" to open (?:the )?(?:context menu|dialog|modal|inline rename)$", "", m[2], flags=re.I
            )
            label = re.sub(r" (?:first|second|third|fourth|last)$", "", label, flags=re.I)
            commands.append(Command(m[1].lower(), arg(label)))
        elif re.fullmatch(r"§\d+", part) and commands and commands[-1].verb == "click":
            commands.append(Command("click", arg(part)))
        elif m := re.fullmatch(r"clear and type (§\d+)", part, re.I):
            commands.append(Command("replace", "", arg(m[1])))
        elif part.lower() == "press enter" and commands and commands[-1].verb == "replace":
            commands.append(Command("enter"))
        elif m := re.fullmatch(r"scroll (down|up) (?:.+? )?until (?:you see )?(§\d+)", part, re.I):
            commands.append(Command("scroll", arg(m[2]), m[1].lower()))
        elif m := re.fullmatch(r"drag (.+) (?:into|onto|to) (.+)", part, re.I):

            def expand(s):
                return re.sub(r"§\d+", lambda match: arg(match[0]), s)

            commands.append(Command("drag", expand(m[1]), expand(m[2])))
        else:
            return []
    return commands


def unique(elements):
    matches = list(elements)
    return matches[0] if len(matches) == 1 else None


def region_named(regions: list[UIElement], phrase: str):
    # A descriptor may contain a color, shape or source column. Require
    # the entire visible label and an unambiguous region.
    return unique(
        e for e in regions if e.name and re.search(r"(?<!\w)" + re.escape(e.name) + r"(?!\w)", phrase, re.I)
    )


def resolve(cmd: Command, snap: UISnapshot) -> dict | None:
    if snap.error:
        return None
    visible = [e for e in snap.elements if e.id > 0 and not e.is_chrome and e.role not in ("doc", "text")]
    regions = [e for e in visible if e.role == "region"]
    if cmd.verb in ("document", "save"):
        if not snap.window or snap.window.process_name.lower().removesuffix(".exe") != cmd.label.lower():
            return None
        doc = unique(e for e in snap.elements if e.role == "doc" and e.is_focused and not e.is_password)
        if not doc or snap.window.process_name.lower() not in ("notepad.exe", "wordpad.exe"):
            return None
        if cmd.verb == "save":
            return {"op": "hotkey", "keys": "ctrl+s"}
        return {"op": "type_id", "id": doc.id, "text": cmd.value}
    if cmd.verb == "drag" and regions:
        src = region_named(regions, cmd.label)
        dst = region_named(regions, cmd.value)
        if src and dst and src != dst:
            return {"op": "drag_id", "from": src.id, "to": dst.id}
        return None
    if cmd.verb == "enter":
        if unique(e for e in visible if e.role == "input" and e.is_focused and not e.is_password):
            return {"op": "key", "key": "enter"}
        return None
    target = unique(e for e in visible if e.name and e.name.casefold() == cmd.label.casefold())
    if cmd.verb == "confirm_click" and target and target.role == "btn":
        return {"op": "click_id", "id": target.id}
    if cmd.verb == "scroll":
        return {"op": "scroll", "direction": cmd.value, "amount": 18} if not target else {"op": "visible"}
    if cmd.verb == "click" and regions and not target:
        if re.search(r"\blabeled\b", cmd.label, re.I):
            target = region_named(regions, cmd.label)
        elif m := re.fullmatch(r"(?:directly on )?(?:the )?(tallest|shortest) bar", cmd.label, re.I):
            # Require a common baseline and comparable widths.
            widths = [e.rect[2] - e.rect[0] for e in regions]
            bottoms = [e.rect[3] for e in regions]
            if len(regions) > 1 and max(bottoms) - min(bottoms) <= 4 and max(widths) <= min(widths) * 1.1:
                top = (min if m[1].lower() == "tallest" else max)(e.rect[1] for e in regions)
                target = unique(e for e in regions if e.rect[1] == top)
    if cmd.verb == "replace" and not cmd.label:
        target = unique(e for e in visible if e.role == "input" and e.is_focused)
    if not target or target.is_password:
        return None
    if cmd.verb in ("fill", "replace"):
        if target.role != "input" or not cmd.value or (cmd.verb == "fill" and target.value):
            return None
        return {"op": "type_id", "id": target.id, "text": cmd.value, "clear": cmd.verb == "replace"}
    roles = {"combo": ("combo",), "item": ("item",), "select": ("radio", "item"), "check": ("check",)}
    if cmd.verb in roles and target.role not in roles[cmd.verb]:
        return None
    if cmd.verb == "check":
        if target.checked is None:
            return None
        if target.checked:
            return {"op": "visible"}
    if cmd.verb not in {*roles, "click", "right-click", "double-click"}:
        return None
    return {
        "op": "click_id",
        "id": target.id,
        "button": "right" if cmd.verb == "right-click" else "left",
        "clicks": 2 if cmd.verb == "double-click" else 1,
    }
