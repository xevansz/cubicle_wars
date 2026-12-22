# Setting up the OptiPlex

## 1. Which Linux: Ubuntu Server 24.04 LTS

- Your OptiPlex 3010's i3 is a 64-bit Ivy Bridge chip. Ubuntu 24.04 runs fine on it and is supported until 2029.
- It ships Python 3.12, which is all this project needs (3.8+ works).
- **Avoid RHEL 10, AlmaLinux 10 and Rocky 10.** They require newer CPU features (x86-64-v3) than this chip has and won't boot.
- Debian 12/13 also works if you prefer it. The rest of this guide assumes Ubuntu.

**Storage:** a 120-240 GB 2.5" SATA SSD (about $15-25) is plenty. **RAM:** 4 GB is enough for the broadcast;
8 GB gives room for rendering reels on the box itself.

## 2. Install

1. On your laptop, download the "Ubuntu Server 24.04 LTS" ISO and write it to a USB stick (balenaEtcher or Rufus).
2. Plug the stick into the OptiPlex, tap **F12** at the Dell logo, pick the USB drive.
3. Choose the default (non-minimized) install, tick **Install OpenSSH server**, skip the optional snaps.
4. Make a normal user for yourself. After the first boot, log in over SSH from your laptop.

```bash
sudo apt update && sudo apt full-upgrade -y
sudo apt install -y python3 python3-venv python3-pip ffmpeg unzip ufw
```

## 3. Put Cubicle Wars on it

```bash
sudo useradd --system --create-home --shell /usr/sbin/nologin cubicle      # the service account
sudo mkdir -p /opt/cubicle_wars && cd /opt
sudo unzip ~/cubicle_wars.zip -d /opt          # the zip contains a cubicle_wars/ folder
sudo chown -R cubicle:cubicle /opt/cubicle_wars
cd /opt/cubicle_wars && sudo -u cubicle python3 -m unittest discover -s tests     # should say OK
```

## 4. Watch it on your home network

```bash
cd /opt/cubicle_wars && sudo -u cubicle python3 run.py tv          # listens on port 8080 on your LAN
```

Open `http://<the OptiPlex's address>:8080/` from any phone or laptop on your Wi-Fi.
(Find the address with `hostname -I`. In your router, reserve that address for the OptiPlex so it never changes.)

## 5. Start at boot

```bash
sudo cp deploy/cubiclewars.service /etc/systemd/system/
sudo systemctl daemon-reload && sudo systemctl enable --now cubiclewars
sudo systemctl status cubiclewars          # should say active (running)
journalctl -u cubiclewars -f               # live log
```

The service listens only on `127.0.0.1`, so it is reachable from the box itself and from a tunnel, but not
directly from your LAN. Use `--bind 0.0.0.0` in the unit file (or the command in step 4) if you also want LAN access.

## 6. Let the public watch (without opening your router)

The safest way is a **Cloudflare Tunnel**: the OptiPlex makes an outbound connection, so you open no ports and your
home IP is never shown.

- **Try it in a minute (free, no account, temporary link):** install `cloudflared` (Cloudflare's docs have the Ubuntu
  package steps), then run `cloudflared tunnel --url http://localhost:8080`. It prints a `https://....trycloudflare.com`
  link you can share. The link changes each time you restart it.
- **Permanent link:** make a free Cloudflare account, add a domain you own (about $10/year), create a named tunnel
  pointing at `http://localhost:8080`, and run it as a service (`cloudflared service install`). Then
  `https://watch.yourdomain.com` is your channel.

Recommended hardening (you know the drill, but for the checklist):

```bash
sudo ufw default deny incoming && sudo ufw allow from 192.168.0.0/16 to any port 22 proto tcp && sudo ufw enable
# add:  sudo ufw allow from 192.168.0.0/16 to any port 8080 proto tcp     if you want LAN viewing too
```

- Keep the OptiPlex on a separate network or VLAN if your router supports it.
- The public page is read-only. The only thing a stranger can send is a suggestion, and it stays hidden until you approve it.
- The viewer cap (`--max-viewers`, default 150, max 4 per visitor) protects the little i3. Raise it only after you've watched the CPU.
- **Rule for later milestones:** the public feed must only ever carry simulated data. When real Wi-Fi and real devices
  arrive, never stream real SSIDs, MAC addresses, IPs or hostnames. Public episodes get a sanitized replay instead.

## 7. Making Reels

Rendering is a deliberate, slow process (a 43-second 1080x1920 video took about 100 seconds on a 2-core cloud machine;
expect 2-4 minutes on the i3). It needs a browser engine, once:

```bash
cd /opt/cubicle_wars
python3 -m venv ~/cw-venv && ~/cw-venv/bin/pip install playwright
sudo ~/cw-venv/bin/playwright install --with-deps chromium
~/cw-venv/bin/python run.py reel --red ghost --blue balanced --seed 6 --watch "watch.yourdomain.com"
```

Output lands in `reels/` as an `.mp4` plus a `.txt` caption you can paste into Instagram.
A week of content in one go: `run.py reel --red random --count 7 --seed 123 --watch ...` (seed 123 just makes the
picks repeatable). Copy the files to your phone and post from the Instagram app, where you can also add a licensed
trending sound.

## 8. Reading your viewers' ideas

```bash
python3 run.py suggestions                    # unreviewed ideas
python3 run.py suggestions approve 3          # show #3 on the page as "planned"
python3 run.py suggestions building 3         # later: building / shipped
python3 run.py suggestions reject 4
python3 run.py suggestions list --all
```

Ideas only appear to the public once you approve them. Nothing a visitor types is ever shown unreviewed.
