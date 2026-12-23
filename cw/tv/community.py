"""The suggestion box.

Viewers can send ideas, but nothing a stranger types is ever shown to other viewers until the owner
approves it from the command line (`python3 run.py suggestions`). Stored as plain files in data/:

  suggestions.jsonl   one line per idea, append-only      {id, ts, name, text, who}
  moderation.json     {id: status}, edited by the owner   new | planned | building | shipped | rejected

`who` is a salted, shortened hash of the sender's address, used only to rate-limit and spot spam.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import threading
import time
from collections import defaultdict
from typing import Dict, List, Optional, Tuple

VISIBLE = ("planned", "building", "shipped")
STATUSES = ("new",) + VISIBLE + ("rejected",)
MAX_TEXT, MIN_TEXT, MAX_NAME = 280, 5, 24
MAX_INBOX = 300                  # unreviewed ideas allowed at once
PER_IP_GAP = 20                  # seconds between ideas from one sender
PER_IP_DAY = 10
_CTRL = re.compile(r"[\x00-\x1f\x7f​-‏‪-‮⁦-⁩]")


def clean(s: str, limit: int) -> str:
    s = _CTRL.sub(" ", str(s or ""))
    return re.sub(r"\s+", " ", s).strip()[:limit]


class Community:
    def __init__(self, data_dir: str) -> None:
        self.dir = data_dir
        os.makedirs(data_dir, exist_ok=True)
        self.sfile = os.path.join(data_dir, "suggestions.jsonl")
        self.mfile = os.path.join(data_dir, "moderation.json")
        self.lock = threading.Lock()
        self.hits: Dict[str, List[float]] = defaultdict(list)
        saltfile = os.path.join(data_dir, ".salt")
        if not os.path.exists(saltfile):
            with open(saltfile, "w") as f:
                f.write(hashlib.sha256(os.urandom(32)).hexdigest())
            try:
                os.chmod(saltfile, 0o600)
            except OSError:
                pass
        with open(saltfile) as f:
            self.salt = f.read().strip()

    # ---- storage ----------------------------------------------------------------------------
    def _read_all(self) -> List[Dict]:
        out = []
        if os.path.exists(self.sfile):
            with open(self.sfile, encoding="utf-8") as f:
                for line in f:
                    line = line.strip()
                    if line:
                        try:
                            out.append(json.loads(line))
                        except ValueError:
                            pass
        return out

    def _moderation(self) -> Dict[str, str]:
        try:
            with open(self.mfile, encoding="utf-8") as f:
                m = json.load(f)
            return {str(k): v for k, v in m.items() if v in STATUSES}
        except (OSError, ValueError):
            return {}

    def _save_moderation(self, m: Dict[str, str]) -> None:
        tmp = self.mfile + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(m, f, indent=1)
        os.replace(tmp, self.mfile)

    # ---- viewer side --------------------------------------------------------------------------
    def submit(self, text: str, name: str, ip: str, now: Optional[float] = None) -> Tuple[bool, str, int]:
        now = time.time() if now is None else now
        text, name = clean(text, MAX_TEXT), clean(name, MAX_NAME)
        if len(text) < MIN_TEXT:
            return False, "Please write a little more (at least 5 characters).", 400
        who = hashlib.sha256((self.salt + ip).encode()).hexdigest()[:10]
        with self.lock:
            stale = [k for k, ts in self.hits.items() if not ts or now - ts[-1] >= 86400]
            for k in stale:
                del self.hits[k]
            hist = [t for t in self.hits[who] if now - t < 86400]
            self.hits[who] = hist
            if hist and now - hist[-1] < PER_IP_GAP:
                return False, "Slow down a little, then try again.", 429
            if len(hist) >= PER_IP_DAY:
                return False, "That's plenty of ideas for today. Come back tomorrow!", 429
            items, mod = self._read_all(), self._moderation()
            if sum(1 for it in items if mod.get(str(it["id"]), "new") == "new") >= MAX_INBOX:
                return False, "The idea box is full right now. Try again later.", 503
            nid = (items[-1]["id"] + 1) if items else 1
            rec = {"id": nid, "ts": int(now), "name": name, "text": text, "who": who}
            with open(self.sfile, "a", encoding="utf-8") as f:
                f.write(json.dumps(rec, ensure_ascii=False) + "\n")
            hist.append(now)
        return True, "ok", 200

    def public_items(self) -> List[Dict]:
        mod = self._moderation()
        out = []
        for it in self._read_all():
            st = mod.get(str(it["id"]), "new")
            if st in VISIBLE:
                out.append({"id": it["id"], "text": it["text"], "by": it.get("name", ""), "status": st})
        order = {s: i for i, s in enumerate(("building", "planned", "shipped"))}
        out.sort(key=lambda x: (order[x["status"]], -x["id"]))
        return out[:30]

    # ---- owner side (command line only) -----------------------------------------------------------
    def listing(self, only: Optional[str] = "new") -> List[Dict]:
        mod = self._moderation()
        rows = []
        for it in self._read_all():
            st = mod.get(str(it["id"]), "new")
            if only is None or st == only:
                rows.append({**it, "status": st})
        return rows

    def set_status(self, sid: int, status: str) -> bool:
        if status not in STATUSES:
            raise ValueError(f"status must be one of {', '.join(STATUSES)}")
        with self.lock:
            if not any(it["id"] == sid for it in self._read_all()):
                return False
            m = self._moderation()
            m[str(sid)] = status
            self._save_moderation(m)
        return True
