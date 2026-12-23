# How Jarvis listens and answers

*Level 4. The voice path in the order the audio takes it, and why each piece is the one it is.*

Out of the box, asking Jarvis something it had to think about meant about six seconds of silence
after I'd finished the sentence. Now it's about 2.6 s, and most of what's left is the agent thinking.
Every number here came off my Hub, with my voice, through the real pipeline, so treat them as one
box and one speaker rather than a benchmark.

```mermaid
flowchart LR
    subgraph Sat[The satellite, on Debian]
        direction TB
        M[2 mics<br/>48 kHz] --> A[WebRTC echo<br/>cancel + gain]
        A --> W[Wake word<br/>2 detectors]
        W --> T[Turn<br/>Silero +<br/>Smart Turn]
    end
    subgraph Pipe[Home Assistant's pipeline]
        direction TB
        S[Parakeet<br/>speech to text] --> I[Intents, then<br/>the cloud agent]
        I --> K[Kokoro<br/>voice]
    end
    Sat --> Pipe
```

The satellite is a patched Linux Voice Assistant on the Hub's Debian side, speech to text and the
voice are Wyoming servers on the Hub too, and the middle is Home Assistant's Assist pipeline in the
VM. What I care about is the time from my last word to Jarvis's first sound, a sum of four stages
each waiting on the one before it:

```math
T = T_{\text{end}} + T_{\text{stt}} + T_{\text{agent}} + T_{\text{tts}}
```

![Two stacked bars. Before: 0.85 s knowing I'm done, 2.9 s speech to text, 0.8 s to the agent's first word, 1 s to Kokoro's first sound, 5.55 s in all. Now: 0.45, 0.35, 0.8 and 1, 2.60 s in all](figures/voice-latency.svg)

*Speech to text was more than half of it. The agent was never the problem.*

## The mics and the echo

The Hub was sold as a conference speakerphone, so I expected echo cancellation in hardware, and there
isn't any on the USB stream. PipeWire's WebRTC canceller does it in software and gets an easy job,
because the speakers and the mics share one USB clock and never drift apart. The Hub's own voice
drops by about 47 dB, which is what lets the wake word listen while Jarvis talks.

The mics are quiet, though. Speech from across the room peaks 15 to 20 dB over the floor with the
hardware gain already maxed, so the canceller's digital gain carries a lot.

## Two wake word detectors

"Hey Jarvis" goes through two detectors at once and either one wakes it: microWakeWord's stock model
with its cutoff at 0.90 (0.97 stock), and openWakeWord's "hey jarvis" at its default 0.5. They miss
different ones. On the calibration session, 53 times "Hey Jarvis" walking around the room,
microWakeWord alone at 0.97 caught 38, and with openWakeWord at 0.30 the pair caught 50. But at 0.30
it also fired on guests talking with no "Jarvis" in it, so I put it back to 0.5, which costs 3 of
those wakes. A false wake in a room with a guest costs more than a repeat.

### Nothing to listen to

Left alone, the satellite sits at 29% of a core all day hearing nothing, and nearly all of that is
openWakeWord. TensorFlow Lite gives each of its three small networks four threads, which mostly wait
for each other. One thread brings it to 22% with the same scores
(`host/patches/wakeword-one-thread.patch`).

The rest is `hub/lva_quiet.py`. Under -70 dBFS the audio is put aside instead of listened to, and the
first block over it hands the model everything from the last 2.6 s before carrying on. openWakeWord
only ever looks back 2.1 s, so it gets what it would have had anyway. I played twelve synthetic "Hey
Jarvis" clips at six levels from -25 dBFS down to -65 both ways. All twelve woke it at every level
either way, no score moved by more than 0.007, and the satellite in a silent room went from 22% of a
core to 4%. Waking lands 0.13 s later at the worst.

It stops helping in a room with a fan, since anything steady over -70 dBFS keeps the model listening.
`LVA_QUIET` moves the line. microWakeWord stays on the whole time, because it only costs 2.6% and it
would lose its estimate of the room's noise every time it stopped.

### The stop word

While Jarvis answers or a timer rings, the satellite also listens for "stop", with microWakeWord's
stock model. It's a blunt one. Over 232 saved requests it fired in 14 with no "stop" in any of them,
on "Spotify", "Help" and a plain "So", and no cutoff keeps the real one and drops the rest. I'm fairly
sure that's what kept cutting the welcome home off, with the house counting it as heard, so
announcements don't listen for it (`host/patches/lva-announce.patch`). "Hey Jarvis, stop" (or "be
quiet") ends one instead.

### One thing at a time

Home Assistant refuses an announcement while another is still going, and what it refused is never
said. So everything the house says out loud goes through `house_control.say`, which waits up to a
minute for the speaker, or 15 seconds for an alarm, and then tries anyway. The two backstops don't
use it, since they're there for when the rest is broken.

## Knowing when I've finished

Home Assistant decides I'm done after a fixed stretch of silence, 0.7 s by default and 1.25 s on
"relaxed". That's too long after "turn off the lamp" and too short when I stop to remember a name. A
person hears a sentence end, so the satellite listens for that itself, with two small models on the
mic stream (`hub/lva_end_of_turn.py`, `host/patches/lva-endofturn.patch`):

- [Silero VAD](https://github.com/snakers4/silero-vad) finds the pauses. It gives a speech
  probability for every 32 ms frame, anything above 0.5 is speech, and it takes four frames in a row
  (128 ms) to count as me talking, so a cough or a door click doesn't reset the pause
- [Smart Turn v3.2](https://github.com/pipecat-ai/smart-turn) hears the last 8 s of audio and says
  how likely it is that I've finished. It was trained on audio, so the intonation counts as much as
  the words. One check takes about 0.1 s on one core, on its own thread so the mic never waits

Smart Turn's reference code gets its input features from the `transformers` library, which is far too
big for the satellite, so they're built in numpy instead, and the probabilities match to four decimals.

At set points $`\tau_k`$ in a pause the satellite asks Smart Turn, and ends the turn if the answer
$`p`$ is sure enough for how long the pause has lasted:

```math
\text{end at } \tau_k \iff p(\tau_k) > \theta_k, \qquad
(\tau_k, \theta_k) \in \{(0.3, 0.98),\ (0.45, 0.95),\ (0.6, 0.85),\ (0.9, 0.5)\}
```

The bar drops because the odds move. Right after I stop, a pause is followed by more speech 44% of the
time, and by 0.9 s it's about 10%, so the longer the pause, the less the model has to prove. If none
of them fire, Home Assistant's own timer, on relaxed, ends the turn at 1.25 s.

I picked the schedule by replaying the 108 turns Home Assistant had saved, 69 of them with speech. It
ends 51 of the 69 early, a median 0.80 s sooner than the old timer, and cut me off twice. Asking at
every pause from 0.2 s on was faster, at 0.96 s, and cut me off six times. Every check goes in the
journal:

```bash
journalctl --user -u linux-voice-assistant | grep "end of turn"
```

`LVA_TURN_CHECKS` changes the schedule without touching the code, and an empty `LVA_END_OF_TURN`
turns the whole thing off.

### Two things the protocol does to you

- `VoiceAssistantRequest(start=False)` is an abort to Home Assistant, so it drops the audio and never
  answers. The way to say "that's all I said" is the last audio message with `end=True`
- Home Assistant clears its audio queue when a run starts, so whatever the satellite sends before
  that is gone, and "who am I" turns into "where am I". Said in one breath, the next word can also
  start up to 0.26 s before the wake word fires

The second one is what `host/patches/lva-preroll.patch` is for. It keeps the last 0.256 s of mic in a
ring buffer, holds the audio until Home Assistant reports the speech-to-text stage started
(`STT_START`, with a 2 s fallback), then sends the lot in one go. That sometimes catches the tail of
"Jarvis" too, so Parakeet's server strips a leading "Jarvis" or "vis" off the transcript. Smart Turn
doesn't get to count that tail as me talking, though. It used to, and a breath between "Hey Jarvis"
and the question ended the turn on the wake word itself, Parakeet heard "Yeah.", and Jarvis stayed
politely quiet.

## Speech to text

Whisper is built around a fixed 30-second window, and its encoder runs over all of it whether I said
two words or twenty. So the time after I stop is a fixed cost plus a slope in $`d`$, the seconds of
speech:

```math
T_{\text{stt}} \approx a + b\,d
```

On my 48 calibration phrases Whisper small came out at $`a = 2.45`$ s and $`b = 0.19`$. Parakeet is a
transducer, whose encoder is only as long as the audio, and its line starts at 0.05 s with a slope of
0.119. It runs through [sherpa-onnx](https://github.com/k2-fsa/sherpa-onnx) on the Hub's i5-7500T in
`hub/parakeet_wyoming.py` (`host/76-parakeet.sh`, about 830 MB of memory), and Whisper stays installed
in the VM as the fallback: `tools/setup_ha.py` picks it if `stt.parakeet` isn't there.

| Model | Words wrong | Exactly right | After I stop |
|---|---|---|---|
| Whisper small, house vocabulary prompt | 12.8% | 24 of 48 | 3.0 s |
| **Parakeet TDT 0.6B v2, house words, level up** | **11.2%** | **29 of 48** | **0.37 s** |
| Parakeet TDT 0.6B v2, level up | 15.4% | 26 | 0.34 s |
| Parakeet TDT 0.6B v2, as shipped | 18.5% | 21 | 0.34 s |

The other local models I tried, the streaming ones included, came out at 16.4% wrong or worse, and
one never finished. Two changes turned Parakeet around:

- **The level.** My voice peaks around -42 dBFS from across the room. Whisper shrugs that off and
  Parakeet doesn't, so each clip gets normalised to a -6 dBFS peak before decoding
- **The house words.** Brand names, the printer's name and the people I talk about are in
  `hub/parakeet-words.txt` plus your own `hub/parakeet-words.local.txt`, and the beam search gets a
  bonus $`\beta`$ for every word piece that continues a phrase on the list. 1.5 is the bottom of the
  curve, and by 3.0 it's at 18.8% wrong, hearing house words that aren't there

The boost and the level were tuned on the same 48 clips they're scored on, so 11.2% is probably a bit
optimistic.

### The TV that kept opening Spotify

It does that at 1.5 too. The wake word misfires on some noise, the level step turns a nearly silent
room up to -6 dBFS, and now there's a loud bit of nothing and a list of words the beam gets paid to
find in it. I ran 307 old recordings back through and 50 of them came out as "Spotify." or "Disney
Plus." with nobody having said it.

So if an answer is nothing but words from the list, the same model hears the clip again without it,
and the answer only stands if the two sound alike ("Spot if I" counts as Spotify). Otherwise it's
whatever the second hearing was, usually nothing. The 50 went to zero and the other 257 came out word
for word the same. With the app names really being said it lost 3 of 160.

## The agent

Home Assistant's own sentences go first ("prefer local intents"), so anything that matches one
exactly, like "turn off the lamp" or "who am I", is answered in milliseconds without leaving the
house. Everything else goes to the cloud agent, `conversation.jarvis_cloud`, which is whichever
provider's conversation integration you added (`voice.cloud_agent` in `house.toml`), with
`ha/context/about.md` and your `about.local.md` as its prompt. On mine that's one of the big hosted
models with low reasoning effort, prompt caching on and up to two web searches a question. A smaller,
faster one from the same provider kept gluing search-result headlines onto its answers whatever the
prompt said.

Its time to the first word is 0.65 to 1.0 s on a plain question, and 3 to 6 s when it needs a search
or a long answer. The prompt asks for speech: lead with the answer, contractions, short sentences, no
parentheses, numbers the way they're said. A reply that reads well and sounds stiff is still a bad
reply.

### Looking things up

The agent used to know the house by its devices and nothing else. One morning I told Jarvis I'd
replugged the car and to stop the alerts, and the answer was that the reminder had no off switch and
the car still looked plugged in, so the reminders would probably keep coming. All of it true, going by
a report from before I'd touched the plug, and no help at all. It had no idea what the house had just
said to me or what was running, and no way to stop it or to write it down for later.

So `custom_components/house_control/lookup.py` gives it five tools on top of Home Assistant's own:

| Tool | What it answers |
|---|---|
| `what_happened` | what the house said by itself, out loud and on the phone, what's running and what ran |
| `find` | anything in the house by name, with its state |
| `read` | how one thing works, with its code, the comments in it, its last runs and what uses it |
| `history` | when something changed |
| `add_to_fix_list` | writes a problem on `todo.house_fixes`, with the last half hour attached |

The code only comes when it's asked for, one automation at a time and 6,000 characters at most, so
"turn off the lamp" costs the descriptions of the tools and that's it. It's read from the packages
themselves because the comments are where the reasons are.

It can read all of that and change none of it. Speech to text gets about one word in ten wrong, the TV
talks too, and I'd rather not find out what "delete the alarm" sounds like from across the room. What
it can do about a nag is `script.quiet_for_now`, which stops a reminder for this charge or this load,
and holds the charger alarm for half an hour at the very most, since that's the one with a bill behind
it. Everything else goes on the fix list and I look at it at a keyboard. The journal,
where people are and have been, the cameras and the phone's own sensors stay out of all five
([privacy.md](privacy.md)).

The prompt also tells it to take my word over a sensor. If I say I've replugged the car and I'm wrong,
the house finds out from the car in twenty minutes anyway.

`tools/rehearse.py` asks a list of questions with everything pretending, so a new prompt or another
model can be tried on "I'm going to bed" without the lights going off:

```
python tools/rehearse.py questions.txt effort=medium
```

## The voice

Kokoro (82M parameters, the int8 ONNX model) runs at about twice real time on the Hub's CPU, through
a Wyoming bridge (`hub/kokoro_wyoming.py`). Home Assistant streams the agent's reply as it's written
and the bridge speaks it sentence by sentence, so the first sound depends only on $`D_1`$, how long
the first piece takes to say, and the synthesis speed $`r \approx 2`$:

```math
T_{\text{tts}} \approx \frac{D_1}{r}
```

To shrink $`D_1`$ the bridge speaks the first clause on its own when the first sentence is long. It
has to be a real clause, four words or more, and never in a sentence with three or more commas, or a
list like "Genius, billionaire, playboy, philanthropist" comes out with a gap in the middle. It also
keeps the last 64 short sentences, so a "Good morning, sir." it has said before starts in under 1 ms
where making it again takes 720.

## What I'd like to build next

Sending the half-finished sentence to the agent while I'm still talking, and throwing it away if I
keep going. With Smart Turn ending most turns in 0.3 to 0.45 s that only saves a few tenths of a
second, so I'd rather wait for Home Assistant's own partial transcripts
([home-assistant/core#184336](https://github.com/home-assistant/core/pull/184336)) than patch around
it. And if the two wake word detectors still miss more than one in twenty, a model trained on my own
voice.

## References

- [Parakeet TDT 0.6B v2](https://huggingface.co/nvidia/parakeet-tdt-0.6b-v2), and [Xu et al. (2023)](https://arxiv.org/abs/2304.06795) for the idea that makes its decoding cheap
- [Radford et al., Whisper (2022)](https://arxiv.org/abs/2212.04356): the 30-second window
- [Linux Voice Assistant](https://github.com/OHF-Voice/linux-voice-assistant): the satellite, and [the Wyoming protocol](https://github.com/OHF-Voice/wyoming) that the speech engines speak

Next: [how the house decides](control.md), the other half of the brain.
