# How the house decides

*Level 3 to 4. The house as a control system: what it estimates, how it filters, who gets to drive
a light, and the math under each block.*

This house is about sixty automations, and for a while every one of them was its own little
controller: read a few sensors, make up its own mind about what they meant, drive a few lights.
That works until two of them disagree, or one misreads the world. So this page is me asking the
question I'd ask at work: if this were a machine, how would I structure the controls?

Almost every actuator here is a switch, so most of the control theory that applies is estimation and
logic: working out what's true, what mode the house is in, and who wins when automations disagree.

## The stack

Sense, estimate, decide, act. Each job is done once, in one place, and everything above it reads
the result instead of redoing it.

| Layer | What | Where |
|---|---|---|
| Blocks | the math: Bayes step, hysteresis, and the settings | `custom_components/house_control/blocks.py`, `param()` in `custom_templates/control.jinja` |
| Estimates | what's true about me and the house | the control core (asleep), `custom_templates/estimates.jinja`, `packages/estimates.yaml`, `packages/occupancy.yaml` |
| Supervisor | the house mode, and who changed it | `packages/house_mode.yaml` |
| Behaviours | looks, routines, the wake-up, the off switches | `lights.yaml`, `routines.yaml`, `presence.yaml`, `wake.yaml`, `controls.yaml` |
| Arbiter | every light command through one gate, with priorities and holds | the control core (`custom_components/house_control`), `script.light_set` |

It's the separation principle from control theory: build the best estimate of the state you can,
then design the controller as if that estimate were the truth. The wake-up asks `sensor.seen_up`
whether I'm out of bed, and nothing else.

| Estimate | Entity | Built from |
|---|---|---|
| Up and about | `sensor.seen_up` | the Hub seeing someone, typing at the computer, "I'm up", the bedroom door in the morning |
| Asleep | `sensor.asleep_belief`, `binary_sensor.asleep` | a Bayes filter, below |
| Someone home | `binary_sensor.someone_home` | the front door and what moves inside after it, below |
| Bathroom occupied | `binary_sensor.bathroom_occupied` | the door shut with the light on |
| Where you are | `person.resident`, Proximity, the arrival timers | phone, zone, distance and direction ([routines.md](routines.md)) |

What each raw signal really says, and how late, is in [sensing.md](sensing.md).

## Estimating "asleep"

Asleep is a hidden state, stepped once a minute by a two-state hidden Markov model run forward,
with the chances of moving between the states set by the context $`u_t`$ (an
[input-output HMM](https://papers.nips.cc/paper/1994/hash/8065d07da4a77621450aa84fee5656d9-Abstract.html)).
Predict, then correct:

```math
\bar b_t = (1 - h_w)\, b_{t-1} + h_e(u_t)\,(1 - b_{t-1})
```

```math
b_t = \min\!\left(\frac{\lambda_t\, \bar b_t}{\lambda_t\, \bar b_t + (1 - \bar b_t)},\; 0.99\right)
```

$`b_t`$ is the belief I'm asleep, $`h_e`$ the chance of falling asleep this minute, $`h_w`$ of
waking, and $`\lambda_t`$ the likelihood ratio of whatever was observed this minute. It's
`asleep_next` in the control core.

The design decision that matters is what counts as evidence. The phone on the charger, the house in
Night, the lights off: those are true for hours at a stretch, and fed in as evidence every minute
they'd multiply into certainty, which is the classic way naive Bayes gets overconfident. So they set
the hazard instead, because a dark, quiet house at midnight makes falling asleep likelier without
proving it happened.

```math
h_e(u_t) = \min\!\Bigl(h_0(\text{hour}) \prod_i m_i(u_t),\ 0.3\Bigr), \qquad h_e = 0 \text{ while I'm typing}
```

| | Value |
|---|---|
| $`h_0`$, 11 PM to 4 AM | 0.008 per minute |
| $`h_0`$, 9 to 11 PM and before 7 AM | 0.003 |
| $`h_0`$, daytime | 0.0003 |
| House in Night | × 3 |
| Every light off | × 2 |
| Quiet for 15 min / 45 min | × 3 / × 6 |
| Phone on the charger, Focus on | × 1.5, × 1.3 |
| TV on | × 0.5 |
| Bedroom door shut at night | × 1.5 |
| $`h_w`$ | 0.002, × 4 from 5 to 11 AM, × 5 while the wake-up runs |

The only evidence each minute is something happening. A sign of life since the last update (the Hub
seeing someone, a light switched by hand, a door inside) is twenty times likelier awake,
$`\lambda = 0.05`$. Typing is a thousand times, $`\lambda = 0.001`$. Nothing happening is no
evidence at all, $`\lambda = 1`$, and then the step is pure prediction.

With no evidence and the context held still, the belief relaxes towards a fixed point, with a time
constant of about $`1/(h_e + h_w)`$ minutes:

```math
b^{*} = \frac{h_e}{h_e + h_w}
```

It can only ever say "asleep" if $`b^*`$ is above the 85% line. At 10 PM with the lamp and the TV
on, even after 45 quiet minutes, $`h_e = 0.003 \times 6 \times 0.5 = 0.009`$ and
$`b^* = 0.009 / 0.011 = 0.82`$, so it will never decide I'm asleep in front of the TV, however still
I sit. After goodnight, in the dark, it crosses 85% in about fifteen minutes.

The 0.99 cap is there for the way back. From 0.99 one minute with a sign of life brings the belief
to about 0.83 and a second one to about 0.2, so two minutes of moving about and I'm awake. From
0.9999 it would take three, and the morning's "is he up?" would be answered late.

![Belief over a whole night: zero through the laptop and the TV, up past 85% fifteen minutes after goodnight, down to zero for the bathroom at 2:10 and back, easing down with the sunrise and gone at 5:26](figures/control-asleep-night.svg)

*A simulated night, run through the same equations as the real one.*

`binary_sensor.asleep` is that belief through a Schmitt trigger ([below](#the-blocks)), on at 85% and
off at 35%. A sleep ring only knows when you fell asleep hours later, so it can't drive anything, but
it can grade the filter: every morning `sensor.asleep_guess_error` is the gap between the filter's
first "asleep" and the ring's bedtime.

## Estimating "someone home": the wasp in a box

The phone isn't the person, and a guest on their own hasn't got mine. The fix is an old one from the
home automation crowd, called the wasp in a box: nobody gets in or out without the front door, so
if anything inside moves after the door closes, someone's in, and they stay in until the door opens
again. It's `occupancy_next` in `estimates.jinja`:

```mermaid
---
config:
  themeCSS: ".edgeLabel, .edgeLabel p, .labelBkg { background-color: var(--bgColor-default) !important } .edgeLabel rect { opacity: 1 !important; fill: var(--bgColor-default) !important }"
---
flowchart TD
    U([unknown]) -->|door closes| C([checking])
    C -->|something inside| I([in])
    C -->|5 quiet minutes| O([out])
    O -->|something inside| I
    I -->|door closes| C
    O -->|door closes| C
```

"Something inside" is the Hub's PIR (not while the robot vacuum is out or just docked), a light
switched at the wall, a door inside, the TV coming on, typing, talking to Jarvis. Only the wall
counts for lights, or turning a lamp off in the app from the stairs would keep the house "in" with
nobody there. `someone_home` is on for `in` and `checking`, so a door closing never makes the house
empty by itself, and without a door sensor it falls back to the phone.

It can be wrong about someone who doesn't move for five minutes, like a guest asleep on the couch.
Five is from the data: of eleven closes with someone inside afterwards, ten showed a sign of life
within 74 s, and the ten minutes it started at left the lights on that long after every exit. A
wrong "out" changes nothing while the phone's home, because leaving needs the phone gone as well. And
leaving with someone still "in" doesn't go Away, it sends a note with a "Nobody's home" button.

## The blocks

The math is the control core's `blocks.py`, plain Python with nothing about the house in it. Each
block takes its state in and hands it back out, and is tested on its own in `tests/test_blocks.py`.

`bayes_step` is the predict and correct pair from the asleep filter, for any hidden thing with two
states. It takes the belief, the chance of staying in the state, the chance of entering it and the
likelihood ratio of what was seen.

`schmitt` is hysteresis, a threshold with a gap in it, and in between the output stays as it was.
With the asleep numbers:

```math
y_t = \begin{cases} 1 & b_t \ge 0.85 \\ 0 & b_t \le 0.35 \\ y_{t-1} & \text{otherwise} \end{cases}
```

A belief wandering around one threshold makes the output chatter, and every chatter is an
automation firing.

![Top: a noisy belief crossing a single 60% threshold many times. Bottom: one threshold flips the output ten times, the Schmitt trigger twice](figures/control-schmitt.svg)

The settings are every threshold and hold time as a named entry in `param()`, which a house can
change under `[params]` in its `house.toml`. The control core reads the same table:

| Setting | Value | Why |
|---|---|---|
| Hold after a light changed by hand | 180 min | the evening's clock changes leave my choice alone |
| Hold on the bedroom for the alarm | 75 min | the sunrise and the escalation own the bedroom until well after the wake time |
| Command settle time | 10 s past the fade | a light finishing its fade isn't a person |
| Command match window, tolerance | 120 s, 6% | a light reporting the asked level late isn't a person either |
| Asleep on, off, cap | 85%, 35%, 99% | the hysteresis band, and the cap that lets two minutes wake it |
| The light curve: ambient in the dark, in full sun, in the wind-down, and the colours | 80%, 50%, 35%, 4000 K to 2700 K | [lighting.md](lighting.md) has the curve |
| Blend step, fade and window | 5% (2 points at least) and 3 mired, 60 s, 45 min | a step a minute nobody notices, for 45 minutes after the clock changed the look |
| Calm | the hour before the planned bedtime | it follows the bedtime |
| Empty after the door, arrival after the door | 5 min, 10 min | the wasp in a box, and how long a door opening counts as "just came in" |

## Who changes the mode

The house is always in one of seven modes (Morning, Day, Evening, Movie, Calm, Night, Away), and
each maps to a look ([routines.md](routines.md)). The house remembers who changed it last
(`input_text.house_mode_by`), because they don't deserve the same respect:

- me, from the dashboard or by voice: always goes, and ends any lights I'd held by hand
- a routine (arriving, movie night, goodnight): goes, at routine priority
- the clock: leaves lights I switched by hand alone, and only moves along a few edges. Night to
  Morning when I'm up near the wake time, Morning to Day at sunrise, Night to Day at 11 AM at the
  latest, Day to Evening with the sun below 3 degrees, and Evening to Calm an hour before bed

## Who gets the light

The looks, the wake-up, the fell-asleep check, movie night and me at the wall all write to the same
lights. [Brooks' subsumption architecture](https://en.wikipedia.org/wiki/Subsumption_architecture) is
the robotics answer, behaviours in layers where a higher one suppresses the ones below without them
knowing. Here that's a priority on every request, lower number wins:

| Priority | Who |
|---|---|
| 1 | the alarm and safety |
| 2 | me, by hand (and the fell-asleep check, which has to beat a light I switched on before dozing off) |
| 3 | routines |
| 4 | the mode's look |
| 5 | background |

Every light command goes through `script.light_set`, which asks the gate first and can leave a
hold behind. A hold on light $`e`$ is $`H_e = (p_h, t_h, \text{source})`$: nothing weaker than
$`p_h`$ may change $`e`$ before time $`t_h`$. The gate for a request of priority $`p`$:

```math
\mathrm{go}(e, p, o) = \bigl[t \ge t_h\bigr] \ \lor\ \bigl[p_h \ge p\bigr] \ \lor\ \bigl[o \land p_h \ge 2\bigr]
```

Equal priority goes (the newest wins, so the alarm's next sunrise step passes its own hold), and
$`o`$ is override, set when I pick a mode myself: it passes my own holds and anything below, never
the alarm's. The arbiter is the control core's `arbiter.py`, and `sensor.light_arbiter` shows what
it's holding.

![A lamp through one evening: Evening picked at 17:02 and it goes, switched off by hand at 18:45, which holds it for three hours, a clock look at priority 4 held, then coming home at 20:18 with override, which goes and releases the hold](figures/control-arbiter.svg)

### What counts as "by hand"

The holds only work if the house can tell me at the switch from itself. Home Assistant's context
isn't enough, because an automation started by the clock leaves no parent id, and neither does a
light reporting back late from a fade. So the gate writes down what it asked each light for before
asking: level $`\ell_c`$, fade $`f_c`$, time $`t_c`$, and where the light started, $`\ell_0`$. A
change of light $`e`$ to state $`y`$ at time $`t`$ is a person only if it carries no parent and isn't
explained by the last command:

```math
\text{explained} = \bigl( t - t_c \lt f_c + 10\,\text{s} \land y \text{ on the way} \bigr) \ \lor\ \bigl( s(y) = (\ell_c > 0) \land \lvert \ell(y) - \ell_c \rvert \le 6\% \land t - t_c \lt 120\,\text{s} \bigr)
```

On the way means on, somewhere between $`\ell_0`$ and $`\ell_c`$ give or take 6%, or off when off is
what was asked. From off there's no knowing the way, since a light switched on comes up at whatever
it had last, so anything goes. A change also has to be real (on to off, or more than 8 of 255 in
brightness) to be looked at at all. A lamp going from one white to another only counts when somebody
asked for it, by voice or in the app, because one back from a restart changes its white too. The context then only says which person: the dashboard and
Jarvis carry a user id, the wall doesn't.

All of this is Python and not templates because a template sensor only writes a command down when the
next event arrives, and the light's answer could beat the record there and look like a hand at the
switch. The core records and sends in the same step. It doesn't wait for the bulb, though a second
command to the same light waits for the first (3 s at the most), so they land in order.

## When a part is missing

A warning that something broke is worth less than something that keeps working. Every action that
talks to a device carries on past a failure (`continue_on_error`), so a dead bedroom light still
leaves the lamp, the voice and the phone. And the wake-up has a backstop that shares nothing with it
but the plan: three minutes past the wake time, if the wake-up isn't running and nothing independent
says I'm up, it goes straight to a critical alert, full volume and the bedroom lights. If the two
fail independently,

```math
P(\text{no alarm}) = P(\text{main fails})\,P(\text{backstop fails})
```

which is the whole argument for them sharing no code. Home Assistant is the part they do share, so
next I'd like a bedroom node with an alarm that doesn't need it ([esp32.md](esp32.md)).

Next: [what the house can see](sensing.md), because every estimate on this page is only as good as
the signals under it.
