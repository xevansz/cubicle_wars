"""Names, hooks and captions: the storytelling layer. Edit freely, nothing here affects the simulation."""
from __future__ import annotations

from typing import Dict, List

RED = {
    "brute": {
        "name": "The Hammer",
        "blurb": "Guesses one person's password again and again",
        "hook": "This hacker won't stop guessing one password. Can the office lock the door in time?",
    },
    "spray": {
        "name": "The Sprayer",
        "blurb": "Tries a few common passwords on every account, from one address",
        "hook": "One hacker. 30 accounts. 10 lazy passwords. Does anyone in this office have a weak one?",
    },
    "ghost": {
        "name": "The Ghost",
        "blurb": "Spreads its guesses over many fake local addresses and works in daylight",
        "hook": "This attacker hides behind dozens of fake local IPs. Can the security bots still spot it?",
    },
    "insider": {
        "name": "The Insider",
        "blurb": "A real employee with real access quietly copies files out",
        "hook": "One employee with real access starts copying the company's files. Who notices?",
    },
}

BLUE = {
    "balanced": {"name": "Team Steady", "blurb": "Careful and fair: rarely locks out innocent people"},
    "sleepy": {"name": "Team Snooze", "blurb": "Quiet and cheap: only reacts to big, obvious trouble"},
    "paranoid": {"name": "Team Twitchy", "blurb": "Reacts to almost anything, even if it annoys everyone"},
    "sleuth": {"name": "Team Sherlock", "blurb": "Connects small clues from different bots into one story"},
}

OUTCOME = {
    "exfil": ("RED WINS", "The data got out."),
    "contained": ("BLUE WINS", "The attacker was stopped."),
    "failed": ("BLUE WINS", "The attacker never got in."),
    "ongoing": ("MIDNIGHT", "The day ended with the attacker still inside."),
}

KIND_LABEL = {
    "spray": "PASSWORD SPRAY", "dist_spray": "SPRAY FROM MANY IPs", "cred_success": "STOLEN PASSWORD?",
    "failed_burst": "BRUTE FORCE?", "off_hours": "ODD HOURS", "geo_anomaly": "NEW COUNTRY",
    "new_host": "NEW HOST", "new_src": "NEW SOURCE", "new_dest": "NEW DESTINATION",
    "exfil_volume": "BIG UPLOAD", "staging": "DATA PULL", "beacon": "BEACON",
}


def red_info(rid: str) -> Dict:
    return RED.get(rid, {"name": rid, "blurb": "", "hook": ""})


def blue_info(bid: str) -> Dict:
    return BLUE.get(bid, {"name": bid, "blurb": ""})


def hook(rid: str, bid: str) -> str:
    return red_info(rid)["hook"]


def result_line(outcome: str) -> List[str]:
    return list(OUTCOME.get(outcome, ("RESULT", outcome)))


def caption(result: Dict, watch_url: str = "") -> str:
    """A ready-to-paste Instagram caption for a rendered reel."""
    r, b = red_info(result["red"])["name"], blue_info(result["blue"])["name"]
    head, tail = result_line(result["outcome"])
    lines = [
        red_info(result["red"])["hook"],
        "",
        f"{r} vs {b}: {head}. {tail}",
        f"Data stolen: {result['exfil_mb']:.0f} of {result['goal_mb']} MB. Blue score {result['blue_score']:.0f}/100.",
        "",
        "Every character here is a little program. The attacks are scripted, the defenders are bots that "
        "never see the answer key, and nothing touches a real network.",
        "",
        "Got an idea for a new attacker, a new defender, or a new office disaster? Drop it in the comments or "
        "on the live page.",
    ]
    if watch_url:
        lines += ["", f"Watch it live: {watch_url}"]
    lines += ["", "#cybersecurity #infosec #blueteam #redteam #homelab #python #simulation #hacking #tech"]
    return "\n".join(lines)
