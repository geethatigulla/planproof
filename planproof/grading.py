"""Deterministic grading of free-text model replies.

No LLM-as-judge: every reply is parsed with rules, so the same reply always
gets the same score. Numeric answers get weighted partial credit.
"""
from __future__ import annotations

import re

from .geometry import ABBREV

_DIR_WORDS = {
    "north-east": "NE", "northeast": "NE", "north east": "NE",
    "north-west": "NW", "northwest": "NW", "north west": "NW",
    "south-east": "SE", "southeast": "SE", "south east": "SE",
    "south-west": "SW", "southwest": "SW", "south west": "SW",
    "north": "N", "south": "S", "east": "E", "west": "W",
}
_NUM_WORDS = {w: i for i, w in enumerate(
    "zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen".split())}
_REV_ABBREV = {v.lower(): k for k, v in ABBREV.items()}


def _norm(s: str) -> str:
    s = s.lower().strip()
    s = re.sub(r"[^a-z0-9 ]+", " ", s)
    return re.sub(r"\s+", " ", s).strip()


def _expand_abbrev(s: str) -> str:
    """'br2' -> 'bedroom 2', 'kit' -> 'kitchen'."""
    def rep(m):
        ab, num = m.group(1), m.group(2)
        full = _REV_ABBREV.get(ab)
        if not full:
            return m.group(0)
        return f"{full.lower()} {num}".strip()
    return re.sub(r"\b([a-z]{2,4}) ?(\d?)\b", rep, s)


def _match_rooms(text: str, choices: list[str]) -> list[str]:
    """Room names mentioned in the text (longest names first so 'Bedroom 2' beats 'Bedroom')."""
    t = " " + _expand_abbrev(_norm(text)) + " "
    found = []
    for name in sorted(choices, key=len, reverse=True):
        n = " " + _norm(name) + " "
        if n in t:
            found.append(name)
            t = t.replace(n, " ")
    return found


_HEDGE_NUM = re.compile(r"\d\s*(?:or|/|to|-|–|~)\s*\d", re.I)
_ROOM_NUM = re.compile(r"\b(?:bedroom|bathroom|bed|bath|br|ba|room|wc|level|floor)\s*\d+\b", re.I)


def _directions_in(raw: str) -> set[str]:
    """Every compass direction named in the text (words or letters)."""
    low = raw.lower()
    found = set()
    for w, d in _DIR_WORDS.items():                  # multi-word names first (dict order)
        if re.search(rf"\b{w}\b", low):
            found.add(d)
            low = re.sub(rf"\b{w}\b", " ", low)
    up = re.sub(r"['’]S\b", "", raw.upper())
    up = re.sub(r"NORTH|SOUTH|EAST|WEST", " ", up)
    found |= set(re.findall(r"\b(NE|NW|SE|SW|N|E|S|W)\b", up))
    return found


def parse(answer_type: str, text: str, choices: list[str] | None = None):
    """Parse one reply. Hedged replies ("2 or 3", "N or NE", "yes/no") parse to None."""
    if text is None:
        return None
    raw = text.strip()
    if answer_type in ("int", "number"):
        raw = _ROOM_NUM.sub(" ", raw)                 # "Bedroom 2 has 3 doors" -> 3
        if _HEDGE_NUM.search(raw):
            return None
    low = raw.lower()
    if answer_type == "int":
        m = re.search(r"-?\d+", raw)
        if m:
            return int(m.group(0))
        for w, i in _NUM_WORDS.items():
            if re.search(rf"\b{w}\b", low):
                return i
        return None
    if answer_type == "number":
        m = re.search(r"-?\d+(?:[.,]\d+)?", raw)
        return float(m.group(0).replace(",", ".")) if m else None
    if answer_type == "yesno":
        found = set(re.findall(r"\b(yes|no)\b", low))
        return found.pop() if len(found) == 1 else None
    if answer_type == "direction":
        found = _directions_in(raw)
        return found.pop() if len(found) == 1 else None
    if answer_type == "choice":
        found = _match_rooms(raw, choices or [])
        return found[0] if len(found) == 1 else None   # several rooms named = hedged reply
    if answer_type == "set":
        return sorted(set(_match_rooms(raw, choices or [])))
    raise ValueError(answer_type)


def parse_reply(answer_type: str, text: str, choices=None):
    """Models sometimes reason before answering. For long replies, trust the
    last line first (where the final answer lives), then the whole text."""
    if text is None:
        return None
    lines = [l for l in text.strip().splitlines() if l.strip()]
    if len(text) > 40 and lines:
        p = parse(answer_type, lines[-1], choices)
        if p not in (None, []):
            return p
        if answer_type in ("int", "number"):
            nums = re.findall(r"-?\d+(?:[.,]\d+)?", text)
            if nums:
                return parse(answer_type, nums[-1], choices)
    return parse(answer_type, text, choices)


def score(task: dict, reply: str) -> dict:
    """Return {'parsed', 'correct', 'score'} for one reply."""
    at = task["answer_type"]
    gold = task["answer"]
    p = parse_reply(at, reply, task.get("choices"))
    if gold is None:                                   # no answer key (user image): parse only
        return {"parsed": p, "correct": None, "score": None}
    if p is None:
        return {"parsed": None, "correct": False, "score": 0.0}
    if at == "number":
        err = abs(p - gold) / max(abs(gold), 1e-9)
        s = 1.0 if err <= 0.05 else 0.5 if err <= task.get("tolerance", 0.10) else 0.0
        return {"parsed": p, "correct": err <= 0.05, "score": s, "rel_error": round(err, 4)}
    if at == "set":
        g, q = set(gold), set(p)
        tp = len(g & q)
        f1 = 0.0 if not g and not q else (2 * tp / (len(g) + len(q)) if (g or q) else 1.0)
        return {"parsed": p, "correct": g == q, "score": round(f1, 4)}
    ok = p == gold
    return {"parsed": p, "correct": ok, "score": 1.0 if ok else 0.0}
