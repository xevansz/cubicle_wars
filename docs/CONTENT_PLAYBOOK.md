# Cubicle Wars: content playbook

An honest plan for turning the simulation into a channel. Nobody can promise views, so this is built around
things you control: a repeatable format, a steady rhythm, and a reason for people to come back.

## The one-line pitch

"A tiny office run by bots. A hacker attacks. Security bots defend. Watch who wins."

## What makes it work

- **It's a story with characters, not a hacking tutorial.** The Ghost, The Hammer, Team Twitchy, Team Snooze. People follow characters.
- **Every clip has the same three beats:** the hook (the attacker's plan), the fight (alerts, locks, data bar filling), and the verdict (RED WINS / BLUE WINS card).
- **The data bar is the tension.** Viewers can see how close the thief is to winning without knowing anything about security.
- **It's different every time.** Four attackers x four defender teams x random offices, so there is always a new fight to show.

## The daily Reel (about 40 seconds)

1. **Seconds 0-3: the hook.** The intro card already says it: "This attacker hides behind 50 fake local IPs. Can the security bots still spot it?" Edit the lines in `cw/tv/story.py` and test which ones get watched to the end.
2. **Seconds 3-35: the fight.** Let it play. Add your own voice-over or a licensed trending sound in the Instagram app.
3. **Last 6 seconds: the verdict card.** The caption's first line repeats the hook, then the result.
4. **Pinned first comment:** "Who should fight next? Reply with a villain or a defender idea." That feeds the suggestion box.

Batch it: one evening a week, `python3 run.py reel --red random --count 7 --watch "your.link"`, review the seven, post one a day.
Skip any fight that is dull (blue wins in 6 seconds with nothing happening) and re-roll with a different seed.

## The weekly rhythm

| Day | Post |
|---|---|
| Mon-Thu | A fight reel |
| Fri | "Patch notes": a 20-second reel showing the new thing you added this week and crediting the viewer whose idea it was (with permission) |
| Sat | A "rematch": the same office, same seed, a different defender, so people see how one change flips the result |
| Sun | A poll in Stories: pick next week's villain from three community ideas |

## A first-month build calendar

Each week's feature is also that week's content, so building the channel and building the product are the same job.

| Week | New thing | Why it's good content |
|---|---|---|
| 1 | Launch: the four attackers, four teams, live page | "The office is open" |
| 2 | Endpoint Guard, a fourth defender who watches what runs on each PC | "A new hire joins the blue team" |
| 3 | An attacker that learns from being caught | "The Ghost remembers what you did last time" |
| 4 | Defender teams that evolve by competing | "We left them to train for a week. Here's the champion." |
| 5+ | Wi-Fi Watcher with simulated radios, then real devices (sanitized) | The big reveal |

Pick the order by what your viewers ask for. Their requests outrank this table.

## Using viewer ideas well

- Review ideas with `python3 run.py suggestions`. Approve the good ones as "planned" so the page shows you're listening.
- Move them to "building" when you start and "shipped" when done. Visible progress is what turns viewers into regulars.
- Credit people by the name they typed (it's their choice). Never use anything from the box you haven't approved.
- Turn the weirdest good idea into a "Viewer's Choice" episode.

## Things to get right from the start

- **Say it's a simulation.** The caption does. Keep it. It builds trust, and it keeps the content honest. This is not real hacking footage.
- **Music:** use sounds from Instagram's own library inside the app. Don't mix commercial songs into the video file; that is a common reason for muted or removed posts.
- **No real people or companies.** The names are generic first names. Keep it that way.
- **Moderate comments and the idea box.** Anything public attracts spam. Nothing in the idea box appears until you approve it.
- **Cross-post.** The same file works on TikTok and YouTube Shorts. Post them all, and track which hook lines win on which platform.
- **The long game.** Most new channels start slowly. Judge it after 60-90 days of steady posting, not after a week.

## What to measure

- Average watch time and the percentage who finish the video (are the first 3 seconds working?)
- Which attacker or team gets the most shares
- How many ideas arrive per 1,000 views (this is your real engagement number)
- Which fights end with a surprise (RED WINS from a clever defender slip) and whether they outperform the safe ones
