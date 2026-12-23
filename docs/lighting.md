# Lighting by layer

*Level 3. How the lights are organised, the curve the ambient light follows through the day, how the
house changes a light without anyone noticing, and what I check before buying another one.*

Daylight is the primary light here and the lamps are the supplement, so for most of a sunny day they
sit low and come up as the daylight goes. The two bad habits a house tends to fall into are switching
the lamps off during the day while someone's home, and putting the harsh overhead on at full in the
morning whether anyone wanted it or not.

## Three layers

Lighting designers layer a room as ambient, task and accent rather than light it from one source.
The house classifies by what a light is for, and how it lights the room is a separate question:

| Light | Layer | How it lights |
|---|---|---|
| A floor lamp | ambient | eye level, soft |
| A strip behind the couch | ambient | indirect, off the wall |
| A bedroom overhead | task (and the sunrise, and the room's stand-in) | overhead, hard |
| A kitchen ceiling | task | overhead, hard, often can't dim |
| A printer's case light | accent | sparkle |

Ambient is the house's job, on whenever someone's home and awake, at a level and colour that follow
the day. Task is the person's: on when they ask or flip the switch, and the house only ever dims it
or turns it off. Accent rides along with the evening. So "should the house switch this on?" has the
same answer for every light in a layer.

One fixture can do two jobs at different levels. A light with the stand-in job takes over its room's
ambient level, in its bottom 15%, when every ambient light in that room is dead, so the lamp's plug
drops and the room gets a low glow instead of going dark. The layers and the jobs are labels, set
from the `[[light]]` tables in `house.toml` ([devices.md](devices.md)).

| Time | Ambient | Task | Accent |
|---|---|---|---|
| Morning | on, 4000 K | when asked (the sunrise light does the sunrise) | on |
| Day | on as a glow, lower in full sun | when asked | as it is |
| Dusk | up as the daylight goes | when asked | on |
| Evening | on, 2700 K | when asked, dimmed if it dims | on |
| Wind-down, 3 h before bed | low, 2700 K, about 30 lux at the eye | discouraged | on |
| Calm, the last hour | the same | dimmed to 20% if it's on | low |
| Night | off | off | off |
| Film | off | off | low |
| Away | off | off | off |

The wind-down comes from [Brown and colleagues' 2022 consensus](https://pmc.ncbi.nlm.nih.gov/articles/PMC8929548/),
the closest thing the field has to agreed advice: at least 250 lux of melanopic light at the eye
through the day, at most 10 from three hours before bed, and at most 1 while asleep. Warm LEDs carry
about a third of their light as melanopic, so 10 is about 30 ordinary lux of warm white. With a 9:40
PM bedtime that makes most of a weekday evening wind-down, so it's a setting
(`input_number.wind_down_hours`) because you might find you disagree with it.

Lamps rather than the ceiling, because how bright a room looks depends on
[the light coming off its walls](https://arrow.dit.ie/sdar/vol2/iss1/3) and downlights mostly light
the floor, and because that evening limit is hard to keep with a bright ceiling in view. The warm
colour at night is for the body clock, since
[colour temperature barely moves](https://eprints.whiterose.ac.uk/98531/) how pleasant a room feels.

## The light curve

The ambient layer's level and colour come from one function of the day, `light_curve()` in the
control core (`custom_components/house_control/curve.py`, with `sensor.light_curve` to watch it),
instead of a number per mode. Daylight first. Until there's a sensor on the window sill it's worked
out from the sun's height $`h`$ and the forecast's cloud cover $`c`$ (0 to 1), with the cloud factor
from Kasten and Czeplak's 1980 fit:

```math
D = \min\!\left(1, \frac{\sin h}{\sin 35^\circ}\right)\left(1 - 0.75\,c^{3.4}\right), \qquad D \in [0, 1]
```

The wind-down comes from tonight's planned bedtime $`t_b`$ and the setting $`H`$ (3 hours), as a
smoothstep over the hour before $`t_b - H`$, and it's 0 from the planned wake time onwards:

```math
w = s\!\left(\frac{H + 1 - (t_b - t)}{1}\right), \qquad s(x) = x^2(3 - 2x) \text{ clamped to } [0,1]
```

Then the two outputs:

```math
\ell = \ell_d - (\ell_d - \ell_s)\,D, \qquad \ell \leftarrow \ell + (\ell_w - \ell)\,w
```

```math
K = 4000 - 1300\,s\!\left(\frac{\tau - 13}{2}\right), \qquad K \leftarrow K + (2700 - K)\,w
```

with $`\ell_d = 80\%`$ in the dark, $`\ell_s = 50\%`$ in full sun, $`\ell_w = 35\%`$ for the
wind-down, and $`\tau`$ the clock in hours, so the colour eases from 4000 K to 2700 K between 1
and 3 PM. $`H`$ is on the dashboard, the rest are in `param()` with the house's
[other settings](control.md). 2700 K is a floor for every light the house sets, because below it a
lot of colour lamps get much dimmer and the wind-down would be two dimmings stacked.

![Two panels across a day from 6 AM to midnight. The floor lamp starts at 80% in the dark morning, falls to 50% in full sun by 10:30 (65% if overcast), rises again toward dusk, then drops to 35% by 6:40 PM for the wind-down. Its colour holds 4000 K until 1 PM, eases to 2700 K by 3, and stays there, the floor](figures/lighting-curve.svg)

*A mid-October day, simulated.*

## Blending, not switching

How fast a change lands should depend on who asked for it, and when the house changes something on
its own, you shouldn't see it happen at all.

| Who asked | How fast |
|---|---|
| You: a switch, Jarvis, the dashboard | under a second |
| A routine you started: movie night, goodnight | a 2 to 5 second fade |
| Coming home | lit before the door opens |
| The house: the curve, Evening at dusk, Calm, Day | a step a minute, too small to see |

Every minute the ambient lights that are on, and not held by hand, take a step toward the curve, and
after the clock changes the mode the other layers blend into the new look the same way. Eyes judge
brightness by ratio (Weber's law), so a step is 5% of the level $`\ell`$ the light is at, rounded up
to a whole point, and 2 points at least. Colour steps in mired, $`M = 10^6/K`$, because equal steps in mired look equal:

```math
\lvert \Delta \ell \rvert \le \max(0.05\,\ell,\ 2), \qquad \lvert \Delta M \rvert \le 3
```

[The NRC's review of dimming](https://www.aceee.org/files/proceedings/2006/data/papers/SS06_Panel4_Paper22.pdf)
found a quick drop of up to about 20% goes unnoticed, and about
[5 mired](https://en.wikipedia.org/wiki/Mired) is the smallest difference people pick out side by
side, so both are well under. Each command carries a 60-second fade, which makes one a minute a
continuous ramp done by the lamp itself.

Some lamps need special handling:

- One that can't do a slow fade stays where it was and wobbles a step either side. A Govee floor lamp
  here does that, so it gets the `no_fade` job in `house.toml` and everything to it goes straight
  there
- 4000 K suits an overhead and not every floor lamp. The `warm` job keeps one at 3000 K or under
  (`kelvin_warm` in `control.jinja`) whatever the look asks for
- Colour and brightness together with a fade can hang a lamp's firmware, so the gate sends them as
  two commands
- A lamp can land a point under what it's asked for. A blend step it already got isn't sent again,
  and it sits a point under until the curve moves on
- A lamp that restarts by itself comes back at its own default colour. A jump to exactly that colour
  (`restart_kelvin` in `control.jinja`) with no command from the house goes straight back instead of
  blending for 40 minutes

## The door

About a second is when you [notice you're waiting](https://nngroup.com/articles/response-times-3-important-limits),
and a hand at the switch also puts a three-hour hold on that light, so a late light doesn't just
annoy once. With a doorbell, the welcome lights go on when it sees you and the phone's already on
the Wi-Fi, which tends to be 2 to 6 seconds before the door opens. `sensor.door_to_light` keeps the
seconds from the door to the first light. The level comes from the curve, so a late arrival is dim
and warm.

## Adding a light

Before buying anything, I work out what it's for, because that picks the layer. Living in the room is
ambient, so a lamp at eye level or something bounced off a wall, and an overhead only if neither
fits. Doing something is task, and the light goes at the task. Something to look at is accent, small
and aimed. Walking at night is a path light, low and amber, on movement. Then the spec check:

- dims to about 1%, because the wind-down lives at the bottom of the range, where cheap drivers cut
  out or flicker
- honours a Matter fade, because that's how the house blends. Home Assistant keeps
  [a list of lights that ignore it](https://github.com/home-assistant/core/blob/dev/homeassistant/components/matter/light.py)
- CRI 90 or more, because low-CRI white makes skin and wood look grey
- 2700 K from real warm-white LEDs, since a colour lamp that fakes it loses half its light down there
- not in view of a big window, which at night is a mirror

After that it's Matter or ESPHome, a room, a layer and a job in `house.toml`, and a dry run of every
look. Next I'd like the window sill sensor and one at eye level ([esp32.md](esp32.md)), so the
daylight and the 30 lux are measured instead of worked out.
