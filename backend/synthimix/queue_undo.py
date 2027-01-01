"""Rueckgaengig fuer die Warteschlange: entfernte Titel kommen an ihre alte
Stelle zurueck. Gemerkt werden nur die entfernten Titel, nicht die ganze Liste —
was inzwischen dazukam oder verschoben wurde, bleibt also erhalten."""
from . import core, store
from .core import _state

MAX = 20
_stack: list[dict] = []


def _current():
    q, ci = _state["queue"], _state["current_idx"]
    return q[ci] if 0 <= ci < len(q) else None


def before():
    """Vor dem Entfernen aufrufen, das Ergebnis danach an removed() geben."""
    return list(_state["queue"]), _current()


async def removed(snap):
    """Nach dem Entfernen: merken, was fehlt, und der Oberflaeche melden."""
    old, cur = snap
    left = {id(t) for t in _state["queue"]}
    gone = [(i, t) for i, t in enumerate(old) if id(t) not in left]
    if not gone:
        return
    _stack.append({"gone": gone,
                   "cur": cur if cur is not None and id(cur) not in left else None,
                   "cur_after": _current()})
    del _stack[:-MAX]
    await core.broadcast({"type": "queue_removed", "count": len(gone),
                          "title": gone[0][1].get("title", "")})


async def undo():
    """Den letzten Schritt zuruecknehmen; nochmal nimmt den davor."""
    if not _stack:
        await core.broadcast({"type": "queue_restored", "count": 0, "title": ""})
        return
    step = _stack.pop()
    q, cur = _state["queue"], _current()
    # War der laufende Titel dabei und laeuft seither kein anderer: Zeiger zurueck
    if step["cur"] is not None and cur is step["cur_after"]:
        cur = step["cur"]
    for i, t in step["gone"]:
        q.insert(min(i, len(q)), t)
    _state["current_idx"] = next((i for i, t in enumerate(q) if t is cur), -1) if cur is not None else -1
    store.save_queue()
    await core.push_queue()
    await core.broadcast({"type": "queue_restored", "count": len(step["gone"]),
                          "title": step["gone"][0][1].get("title", "")})
