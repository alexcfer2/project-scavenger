"""What's news. Plain Python, so it can be tested without Home Assistant.

Something is news when it wasn't there last time. Not on the very first look (that's just how things are), not after a
restart (what was known is remembered), and not when it comes back within hours of going (a device that flaps).
"""

from __future__ import annotations

FLAP = 6 * 3600
TOGETHER = 3  # more than this at once becomes one message
WORDS = {"difference": "differences from your design", "alert": "things to look at"}


def compare(known: dict | None, items: dict[str, list[dict]], now: float) -> tuple[dict, list[dict]]:
    """known: {"difference": {key: title}, "alert": {...}, "gone": {"difference|key": when}} or None on the first look.
    Returns what's known from now on, and the messages to give."""
    fresh = {kind: {i["key"]: i["title"] for i in found} for kind, found in items.items()}
    if known is None:
        return {**fresh, "gone": {}}, []
    gone = {k: t for k, t in known.get("gone", {}).items() if now - t < FLAP}
    out = []
    for kind, found in items.items():
        before = known.get(kind, {})
        new = [i for i in found if i["key"] not in before and f"{kind}|{i['key']}" not in gone]
        if len(new) > TOGETHER:
            out.append({"type": kind, "title": f"{len(new)} new {WORDS[kind]}",
                        "explanation": ", ".join(i["title"] for i in new)[:500], "key": ""})
        else:
            out += [{"type": kind, "title": i["title"], "explanation": i["explanation"], "key": i["key"]} for i in new]
        over = [k for k in before if k not in fresh[kind]]
        gone |= {f"{kind}|{k}": now for k in over}
        if len(over) > TOGETHER:
            out.append({"type": f"{kind}_resolved", "title": f"{len(over)} {WORDS[kind]} resolved", "explanation": "", "key": ""})
        else:
            out += [{"type": f"{kind}_resolved", "title": before[k], "explanation": "", "key": k} for k in over]
    return {**fresh, "gone": gone}, out
