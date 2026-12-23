# Cubicle Wars

A virtual office where a red-team bot attacks and a blue team of cooperating bots defends. Everything runs
as a simulation on one machine (built to run on a Dell OptiPlex). It is pure Python standard library, so
there is nothing to install. **No real network traffic is generated**; all addresses are from the
documentation ranges (RFC 5737).

## Run it

```bash
python3 run.py list                                   # playbooks and blue teams
python3 run.py duel --red ghost --blue balanced --seed 3   # one round + morning briefing
python3 run.py league --seeds 20 --jobs 2             # everyone vs everyone, with Elo ladders
python3 run.py quiet --seeds 40                       # days with no attacker: who's jumpy?
python3 -m unittest discover -s tests                 # self-checks (add -W error::DeprecationWarning -I for strict mode)
```

Needs Python 3.8+. `--jobs` is the number of worker processes (2 is right for a dual-core i3).
Add `--out results/x.json` to save the full numbers.

## The live channel (milestone 2)

```bash
python3 run.py tv                         # the live floor plan: http://<this machine>:8080/
python3 run.py reel --red ghost --blue balanced --seed 6 --watch "your.link"   # 1080x1920 mp4 + caption
python3 run.py suggestions                # review ideas viewers sent (nothing shows publicly until you approve)
```

The page opens in **Story view** (an angled office: people walk in, sit at laptops, chat, the bots float around)
and has a **Story / Data** switch for the flat floor plan. Reels use Story view by default; add `--view data` for the flat plan.
The page time-lapses through quiet stretches and slows down when something happens. It shows desks, the server
room, the firewall, the three blue bots passing alerts to the Coordinator, packets flying, locks and blocks,
the data-stolen bar and a ticker. The "X-ray" switch shows what the attacker is really doing.
Setup on the OptiPlex (Ubuntu, start at boot, public link through a tunnel) is in `docs/SETUP_OPTIPLEX.md`;
the posting plan is in `docs/CONTENT_PLAYBOOK.md`. Replays of saved episodes: `/?ep=/episodes/<name>.json`.

## The cast

| Bot | Side | Job |
|---|---|---|
| **Employees** | neutral | ~30 people who log in, mistype passwords, work late, travel, pull files, browse, and run a regular cloud-sync. Admins run a nightly 2 GB backup. This noise is what makes detection hard. |
| **Intruder** | red | Four playbooks: `brute` (loud), `spray` (patient), `ghost` (distributed spray from US-looking IPs, business hours, jittery and small), `insider` (valid access, stays late). |
| **Gatekeeper** | blue | Watches logins: failure bursts, password sprays, successful logins after failures, new countries/sources/hosts, odd hours. |
| **Sentinel** | blue | Watches traffic: outbound volume, file-server pulls, regular "beacons", never-seen destinations. |
| **Coordinator** | blue | The team lead. Links alerts about the same user / workstation / address, adds up the weak signals (with a bonus when different bots agree), and decides: lock an account, isolate a workstation, block an address. |
| **Referee** | neutral | Knows the truth. Scores each round. |

The office deliberately has **no automatic lockout and no firewall of its own**: anything that stops the
attacker is the blue team's decision.

## How a round works

1. Two normal days pass. The blue team only *learns* what normal looks like (login hours, usual hosts,
   traffic volumes, known destinations).
2. On the third day the Intruder starts its playbook at a random time in its window.
3. Blue bots judge live events against what they learned and talk through the message bus.
4. The Referee scores the day.

The same seed gives every matchup the identical office day, and the employees' behaviour never depends on
what the defenders do, so results are comparable and reproducible. A test also guarantees the blue
code never touches the Referee's answer key.

## Scoring

Blue score (0-100): `100 x (1 - share of the data goal stolen)`, plus up to 10 for a fast, genuine
detection, minus 8 per wrong response (locking an innocent user, blocking an innocent address, isolating an
innocent workstation), minus 0.1 per minute an innocent person lost during their workday.
Red score is the share of the 600 MB goal stolen. Elo ladders are kept separately for red and blue.

## Tuning knobs

Every blue threshold lives in `cw/genome.py` (a `Genome`). Four presets compete: `balanced`, `sleepy`
(lazy and quiet), `paranoid` (fast and jumpy), `sleuth` (leans on cross-bot agreement). `Genome.mutate()` is
already there for the evolution milestone.

## Where things are

```
run.py            command line
cw/world.py       the office: users, hosts, locks, blocks
cw/employees.py   normal behaviour
cw/red.py         Intruder + playbooks + the answer key (Truth)
cw/blue.py        Gatekeeper, Sentinel, Coordinator
cw/genome.py      blue tuning knobs and presets
cw/referee.py     scoring
cw/league.py      matchups, Elo, standings
cw/adapt.py       adaptive attacker memory and learning (saved to data/red_brain.json)
cw/narrator.py    morning briefing text
cw/tv/            live broadcast: director.py (pacing, events), server.py, community.py (suggestion box),
                  reel.py (video recorder), story.py (names and hooks), web/ (the floor-plan page)
deploy/           systemd service file
docs/             OptiPlex setup guide, content playbook
tests/            self-checks
```

## Roadmap

- [x] **1. Virtual office, employees, 4 attack playbooks, 3-bot blue team, referee, league, briefing**
- [x] **2. Live floor-plan broadcast, public viewing, Reel recorder, suggestion box**
- [x] **2c. Angled Story view with a flat Data-view toggle**
- [ ] 2b. Endpoint Guard bot (process and file events)
- [x] 3. Red team that adapts (learns which detections fire and changes tactics)
- [ ] 4. Evolution: breed blue genomes and red playbook parameters; optional LLM-written briefings
- [ ] 5. Wi-Fi Watcher with simulated radios (`mac80211_hwsim`)
- [ ] 6. Real Wi-Fi and real devices alongside the simulation

## The adaptive attacker (milestone 3)

For each playbook and blue team, the Intruder remembers which tactics worked and tries variations on them
(`cw/adapt.py`). It only learns from what an attacker could see: whether it got in, how long it kept access,
and how much data it got out. The live show does this by default and saves to `data/red_brain.json`.

    python3 run.py brain                  what it learned, tested on unseen days
    python3 run.py train --rounds 200     let it practise (on the server, run as the `cubicle` user)
    python3 run.py duel --red insider --blue balanced --adaptive
    python3 run.py tv --fixed-red         switch learning off

To make it forget, delete `data/red_brain.json`.

## License

Check license at 

