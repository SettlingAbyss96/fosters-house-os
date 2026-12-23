# What stays home

The way this goes wrong is boring and permanent: someone forks the repo to keep their own changes,
commits `house.toml` along with everything else because `git add .` doesn't ask, pushes it, and
now their Wi-Fi's name, their addresses and the iCal link that shows when they're out are on GitHub,
where even a force-push doesn't really take them back. So the house is never inside the clone at
all, with a check at every way out for whatever slips past anyway.

## Your house, in a folder of its own

Two folders next to each other. One is this repo, the same for every house. The other is yours, a
private repo of its own if you'd like the history, and it holds the house and nothing else:

| In the house folder | What's in it |
|---|---|
| `house.toml` | your rooms, devices, addresses, your Wi-Fi's name, what Jarvis calls you and the printers |
| `ha/context/about.local.md` | what Jarvis knows about the household |
| `hub/parakeet-words.local.txt` | the words speech to text should lean towards: names, places |
| `hub/digest.toml`, `hub/journal.toml` | what the welcome home reads, what the journal asks about, the places you name |
| `tv/debloat.txt`, `tv/before.txt` | the TV's own debloat list and how it was before |
| `private-words.txt` | what the checks below stop on besides `house.toml`: names, the street, where you work |
| `ha/config/`, `ha/dashboards/` | packages and dashboards of your own, laid over this repo's |

`python tools/house.py use ../my-house` tells the clone where it is, and the clone keeps that in
its `.git/config`, which is never in a commit. The deploy builds what goes to Home Assistant into
`.build/` in the house folder, so nothing made from the house lands in the clone either.

The quick way still works: `house.toml` and the rest in the clone itself, all in `.gitignore`.
It's fine for a first evening, and exactly as safe as every `git add` after it.

## Where the secrets live

None of these is ever in the repo or in `house.toml`:

| Secret | Where it lives |
|---|---|
| Home Assistant's long-lived token | `~/.config/ha-hub/token` on your computer |
| The broker login the Hub's services use | `/etc/ha-hub/mqtt.env` on the Hub, and in the Mosquitto app |
| ESPHome's Wi-Fi, API key and update password | `/opt/ha-hub/esphome/secrets.yaml` on the Hub, made by `host/78-esphome.sh` |
| The cloud agent's API key, the Oura app's client ID and secret | inside Home Assistant |
| HASS.Agent's token and MQTT login | on the computer, typed into HASS.Agent's own setup |

## What leaves the house, and to whom

The mics are processed on the Hub, so no audio goes anywhere and nothing is recorded, unless you
turn on Home Assistant's own debug recordings. Where you've been stays on the Hub too: the journal
matches positions against its own copy of the map, and no position, place name or answer goes to the
cloud agent. What does go out:

| What | To whom | When |
|---|---|---|
| What you said after the wake word, as text, plus the prompt (`about.md`, `about.local.md`) and the names and states of every entity exposed to voice | your cloud agent's provider | a question the built-in sentences don't cover, the welcome home, the morning briefing |
| What Jarvis looks up to answer you: things the house said, an entity's state and history, or the code of an automation | the same provider | when the question needs it, one thing at a time |
| Searches the agent decides to run | the provider's search | news, anything you ask about the world |
| Your home's location | the weather service (met.no by default) | every forecast |
| The phone's location | your Home Assistant, through whatever you use to reach it from outside | as the phone reports |
| A box around home, its four corners and nothing else | OpenStreetMap's Overpass API, for the journal's map | once a month, if the journal's on |
| Sleep and activity | Oura's API, your own account | if you use the ring |
| A refresh or warming the car up | the car maker's cloud | when you ask, and the integration's own polling |

Looking things up reaches further than the short list the deploy exposes to the agent, so the tools
refuse the journal and everything made from it, positions, places, trips, cameras, the calendar and
the phone's sensors by name (`PRIVATE` in `custom_components/house_control/lookup.py`), unless you've
exposed one yourself. A question the journal asked out loud shows up as "asked about the day" and no
more, and with guest mode on, what only went to the phone stays there.

The deploy exposes that short list on purpose. `about.local.md` goes with
every request, so I'd write it the way you'd brief someone you trust but don't know well.

## What's fenced on the network

The speech engines' ports (Kokoro 10210, Parakeet 10310, and Ollama's 11434 if it's on), the
digest's 10230 and the journal's 10231 answer only the Home Assistant VM, by its MAC address, and
the Hub itself. The kiosk's Chromium debugging port is bound to 127.0.0.1. Moonraker, if you have a
Klipper printer, trusts your whole network by default, so anything on your Wi-Fi can drive the
printer.

## The checks

```bash
python tools/privacy_check.py --install
```

That puts three git hooks in the clone, and they look at what a commit adds, what its message says,
and every commit a push is about to send, because something added and taken out again two commits
later is still in the history. Each stops on any value from your `house.toml`, anything in
`private-words.txt`, one of your own files being committed at all, and anything shaped like a token,
a private key, a private network address, a MAC address or an email.

By hand, `privacy_check.py` reads the working tree, and `--history` reads every commit there is.
It's a net, not a guarantee. It doesn't know that a story about your week is private, so read your
diff too. If something did get pushed, rotating it (a new token, a new Wi-Fi password) is the fix
that actually works, since rewriting history only hides it from people who haven't looked yet.