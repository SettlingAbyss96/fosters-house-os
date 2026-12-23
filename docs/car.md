# The car

*Level 2 to 3. What the house knows about the car, what it works out from that, and what it does
with it. The Home Assistant side is `packages/car.yaml`, and the history and the sums are
`hub/hub_car.py` on the Hub, next to the journal ([journal.md](journal.md)).*

The car talks to Home Assistant through its maker's cloud, for this house Audi Connect on a US
myAudi account, and `tools/setup_ha.py car` renames what the integration makes onto `car_` names so
nothing else in the house cares which make it is ([devices.md](devices.md) has the list). It updates
every 15 minutes at best, and most of what's odd below comes from that. There's no parked position
on this account and no charge limit on the US API. The login can also just die, so `car_watchdog`
reloads it after 30 minutes unavailable and checks again every hour after that.

The cloud only ever knows what the car is right now, so `car_to_journal` sends the Hub a snapshot
whenever something changes and once an hour regardless, and Home Assistant reads the drives, the
charges and the sums back every 5 minutes as `sensor.car_story`. None of it leaves the house
([privacy.md](privacy.md)).

## Coming off the charger in time

A public charger bills by the minute once the car stops charging and is still plugged in. A charge
ending with the plug still in sends the phone a message with "Unplugged" and "15 more minutes" on
it, and the Hub says it too if I'm home and up, again every 10 minutes until it's unplugged or three
hours have gone. Being plugged in with no session started costs nothing, so the plug on its own
never starts any of it. Going out the door (or off the Wi-Fi, or into CarPlay) stops the reminders
until I'm back and the car has sent a report from after that, because Audi runs 10 to 15 minutes
behind and a "still plugged in" from before I got there is just noise.

The charger at home gives a session 4 hours from the moment it starts charging, then 20 minutes of
grace and then $20 an hour, which is predatory, but it's their charger and their rules.
`input_number.car_home_charger_hours` holds the limit and `input_number.car_home_charger_grace` the
grace, and a charge starting at home turns into a deadline, `sensor.car_unplug_by`, the hours from
the start or the end of the charge, whichever comes first. The car only shows a charge going since
the last report, so the house counts from the earliest it could have started, and when that's more
than 10 minutes out the phone asks "Just now?", and a tap moves the count. The bedtime nudge says
when it has to come off, and so does going to Night. That deadline uses Audi's done-at estimate
while it charges, but the reminders and the alarm don't. Nothing's billed during a charge and the
estimate runs early (one said 2:02 and the charge went on to 2:09), so until the car says it's done
they only go by the hours. The grace then counts from the report that said done, not from when it
reached the house.

Taking the plug out and putting it straight back in buys another 4 hours, and that's two minutes at
the car between two reports, so the first time I did it the car never said it was unplugged and the
alarm kept ringing about a session that was over. Now a charge starting again after the last one
used up its hours is a new session, because the charger wouldn't have let the old one carry on, and
the count starts from the last report that didn't show it charging. One that stopped sooner might
still be the same session, so it keeps its count. "Plugged back in" on the notification, or telling
Jarvis, does it without waiting for a report. It counts from 15 minutes before I said it to be on
the safe side, and if the car then says it's plugged in and not charging for 20 minutes, the old
count and its alarm come back.

15 minutes before the session ends it's the ordinary reminders, unless it's Night. 5 minutes before
the fees start it's an alarm, built the way the wake-up is ([routines.md](routines.md)):

- Jarvis at full volume on the Hub and the computer whatever the mode, and critical alerts on the
  phone, every 3 minutes, until the car says the plug is out. If the house thinks I'm asleep, Night
  or not, the bedroom lights go full too, from the first round
- A sign I'm on it makes it quiet. The phone coming off its charger buys 6 minutes, out the door or
  off the Wi-Fi or into the car buys 15, and "On my way" buys 10. At the end of the quiet it asks
  the car for fresh data and only comes back if the car still says plugged in, and from then on only
  "On my way" quiets it
- The "Unplugged" button doesn't end anything by itself, because unlocking the cable at the charger
  leaves it in the car with the meter still running. A tap only asks the car for fresh data
- A restart picks the alarm back up, and a backstop with none of the alarm's code goes off 3 minutes
  before the fees and again as they start if the car's still in

## Drives and charges

The car's trip memory keeps adding to the same trip until the car's been parked for about two hours,
so a run to the shop and back is one trip. The phone splits it properly. Every car leg in the
journal's trips goes to the car trip it belongs to, a stop of 15 minutes or more makes it two
drives, and each gets a from and a to with the journal's names. The car's timestamp on a trip can be
hours late, so a trip's time comes from the odometer instead. A car leg in the phone with no trip in
the car's memory is somebody else's car and it's left out. Where the car is parked is wherever the
phone stayed after the car's last drive.

A charge is a plug in to a plug out, with the charge at both ends, the peak power, when it finished,
and how long it sat plugged in after that.

## How far it'll go

Range is the charge $`s`$ as a fraction times what the battery holds $`E`$, over what a kilometre
costs at today's temperature, and the house goes by whichever is lower, that or the car's own
figure:

```math
d = \frac{s \, E}{c(T)}, \qquad c(T) = a + b \max(0,\ 20 - T)
```

with $`T`$ in °C. Heating the cabin and the battery costs roughly a fixed amount for every degree
below comfortable, so $`c(T)`$ is fitted by least squares to each trip's consumption against the
outside temperature. It wants 8 trips spread over at least 6 °C before it says anything, because two
weeks of the same weather gives a slope made of noise. The knee at 20 °C is my guess and nothing
more.

The car never says what the battery holds today, but every trip carries its own energy, $`d_i c_i`$,
and the charge drops by a known $`\Delta s`$ between two charges, so

```math
E \approx \frac{\sum_i d_i c_i}{\Delta s}
```

over stretches of at least 15 % of charge and 20 km, with the trips covering at least 90 % of the
odometer, taking the median of the last 6 stretches once there are 2. `usable_kwh` under `[car]` in
`hub/journal.toml` is what the battery held new, and with it set the page shows the estimate as a
percent of that. I don't trust it much yet. It's an estimate of an estimate, good for a trend over a
year.

Tomorrow is the median of the last 4 of the same weekday, and what it needs is that with a margin
and a reserve, both in `[car]`:

```math
d_{\mathrm{need}} = 1.3\, d_{\mathrm{tomorrow}} + 25\ \mathrm{km}
```

## What the house does with it

- `sensor.car_status` is Charging, Plugged in, Parked or No data, with a spoken line for Jarvis
- `binary_sensor.car_needs_attention` is on for anything left unlocked or open, or not enough for
  tomorrow, and Jarvis mentions it at the bedtime nudge, at most once in 8 hours
- "How's the car", "where's the car", "warm up the car" and "turn off the car's climate" work by
  voice. Warming up goes to `input_number.car_climate_temp`, and off the plug that comes out of the
  battery, so the button on the page asks first
- The tile on Home is the charge as a ring, yellow at 60 miles of range or under and red at 30 or
  under (`low` and `mid` on the card, in the house's units), green while it's charging, amber when
  it's done and still on the charger at home, and pulsing red in the last half hour of that

What I'd like to try next is an OBD-II dongle with Wi-Fi, WiCAN being the open one, reading the
car's own bus in real time instead of every 15 minutes through somebody else's cloud. How not to
drain the 12 V battery while it's parked is the part I'm least sure about.
