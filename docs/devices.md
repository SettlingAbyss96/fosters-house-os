# What the house expects

The packages don't care what brand anything is, they care what it's called. Every package in
`ha/config/packages/` reads a fixed set of entity names, `person.resident`, `vacuum.robot_vacuum`,
`binary_sensor.front_door` and so on, and `tools/setup_ha.py` renames your devices onto those names
from `house.toml`. I've only run it with the devices I own, which the "tested with" column says, so
anything else is a good guess rather than a promise.

## One resident

The whole house is built around one person living alone. Presence is one phone, the wake-up wakes
one person, and the asleep filter models one sleeper. Guest mode covers having people over. Two
people with two phones would need real changes, and I'd start in `presence.yaml` and the asleep
filter in `custom_components/house_control`.

## Always there

| Entity | From |
|---|---|
| `binary_sensor.hub_500_motion`, `light.hub_500_screen`, `sensor.hub_500_*` | the Hub's own services (`host/50-screen.sh`, `host/55-stats.sh`) |
| `assist_satellite.hub_500_voice_assist_satellite`, `media_player.hub_500_voice_media_player`, `switch.hub_500_voice_mute` | the voice satellite (`host/70-voice.sh`), once Home Assistant adds it |
| `tts.kokoro`, `stt.parakeet` | the speech engines on the Hub (`host/74-kokoro.sh`, `host/76-parakeet.sh`) |
| `weather.forecast_home`, `sun.sun` | Home Assistant's defaults |

## You and the phone

| Entity | How it gets there |
|---|---|
| `person.resident` | your person in Home Assistant, named in `resident.person`, renamed by the deploy |
| `device_tracker.phone`, `sensor.phone_ssid`, `sensor.phone_battery_state`, `binary_sensor.phone_focus` | the companion app, with the phone called `Phone` in it |
| `notify.mobile_app_phone` | the same name. The app's own can't be renamed after the phone signs in, so name the phone first, or put the one it got in `devices.phone_notify` and the deploy adds this name on top |
| `sensor.home_resident_distance`, `sensor.home_resident_direction_of_travel` | the Proximity integration, which the deploy adds |
| `input_text.home_wifi` | `resident.home_wifi`, your network's name |
| `sensor.phone_geocoded_location` | the companion app's geocoded location, if you turn it on, so the journal can name a place the map doesn't know ([journal.md](journal.md)) |
| `sensor.phone_activity`, `sensor.phone_bssid`, `sensor.phone_last_update_trigger` | the companion app's motion activity, Wi-Fi access point and update trigger, for the journal's trips and stays |
| `zone.work` | a zone you make called Work, big enough for the whole site, so the journal asks about work once a day |

Tested with an iPhone. Android's app has the same sensors under the same names. The Shortcuts that
make leaving and arriving quick are iOS automations, and on Android, Tasker can run the same scripts
([sensing.md](sensing.md)).

## Lights

Every light gets a layer and, if it needs one, a job. Both are labels the deploy sets from the
`[[light]]` tables, and the looks find lights by label ([lighting.md](lighting.md)).

| Label | What it means |
|---|---|
| `light_ambient` | a lamp: the soft light the room lives in. On whenever someone's home and awake, following the light curve |
| `light_task` | an overhead or a work light. On only when someone asks or switches it on; a look only dims it or turns it off |
| `light_accent` | decoration, a printer's case light. On through the evening, never off mid-print |
| `light_sunrise` | the light the wake-up fades up. One or more, usually the bedroom overhead |
| `light_bedside` | the bedside lamp: on with the alarm, left on at Night if it's on (reading in bed) |
| `light_no_dim` | a dimmer switch on bulbs that can't dim: only ever full or off |
| `light_warm` | a colour lamp the looks never take cooler than `kelvin_warm` (3000 K), mornings and Bright included |
| `light_no_fade` | a lamp whose firmware can't fade: everything goes straight there, the blend's steps included |
| `light_stand_in` | takes over its room's ambient light, low, when every lamp in the room is dead |
| `light_keep` | left alone by every look but Night, Away and lights out (a bathroom light on the fan's switch) |

A plug with a lamp on it is fine: give its switch as the `entity`, and the deploy wraps it as a
light with Switch as X.

## Doors

| Entity | What uses it |
|---|---|
| `binary_sensor.front_door` | someone home without the phone (the "wasp in a box", [control.md](control.md)), leaving, arriving |
| `binary_sensor.bedroom_door`, `binary_sensor.bathroom_door` | the vacuum skips a room behind a shut door, the asleep filter, the bathroom being occupied |

Any other door sensor labelled `room_door` counts for the vacuum too, by the room it's in. Tested
with Aqara door sensors through the G410's Zigbee hub, bridged over Matter. Without a front door
sensor, home is simply the phone being home.

## The rest, each optional

Each of these sits there doing nothing until its entities exist. Leave the line in `house.toml`
empty and nothing is lost but that part.

| Part | The names it reads | Tested with | In `house.toml` |
|---|---|---|---|
| TV | `media_player.fire_tv` underneath, `media_player.tv` on top, `sensor.tv_status` | a TV with Fire TV built in, over ADB | `[fire_tv]` |
| Vacuum | `vacuum.robot_vacuum`, `sensor.robot_vacuum_*`, `binary_sensor.robot_vacuum_cleaning`, `binary_sensor.robot_vacuum_mop_attached`, `binary_sensor.robot_vacuum_dock_clean_water_box` and `_dock_dirty_water_box`, `select.robot_vacuum_mop_mode` and `_mop_intensity`, the `button.robot_vacuum_*_consumable` resets | a Roborock with a self-washing dock | `devices.vacuum` |
| Doorbell | `event.doorbell_ring`, `camera.doorbell`, `binary_sensor.doorbell_motion`, `sensor.doorbell_battery`, `binary_sensor.face_*` | an Aqara G410 over HomeKit Controller | `devices.doorbell`, `resident.face` |
| Computer | `sensor.computer_session_state`, `sensor.computer_last_active`, `sensor.computer_monitor_power_state`, `button.computer_lock`, `media_player.computer`, `notify.computer`, and `sensor.desk_power` from a measuring plug | a Windows laptop with HASS.Agent | `devices.computer`, `devices.desk_power` |
| Printers | `sensor.klipper_*`, `number.klipper_*_target`; `sensor.bambu_*`, `light.bambu_chamber_light` | Moonraker, ha-bambulab | `devices.klipper`, `devices.bambu`, `[klipper]` |
| Car | `sensor.car_battery`, `sensor.car_charging_state`, `sensor.car_charging_done_at`, `binary_sensor.car_plugged_in`, `sensor.car_range`, `_charging_power`, `_charging_time_left`, `_odometer`, `_trip`, `_charging_type`, `binary_sensor.car_unlocked`, `_doors_open`, `_windows_open`, `_trunk_open`, `button.car_refresh` ([car.md](car.md)) | an Audi through Audi Connect, on a US myAudi account | `extras.install` |
| Washer | `sensor.washer_current_status`, `sensor.washer_remaining_time`, `event.washer_notification`, `event.washer_error` | LG ThinQ | `devices.washer` |
| Work calendar | `calendar.work` | a free/busy iCal address | `[calendar]` |
| Sleep tracker | `sensor.oura_ring_*` | an Oura ring, through the community integration | `extras.install` |
| Cloud agent | `conversation.jarvis_cloud` | any provider whose conversation agent has a prompt field | `voice.cloud_agent` |

The TV has more optional pieces in `tv/`, a debloat and a small app that keeps ADB debugging on
([tv/README.md](../tv/README.md)).

`[devices]` renames by prefix: give any one entity of the device, and every entity on that device
that shares its name moves over. `vacuum.roborock_s8` becomes `vacuum.robot_vacuum`, and
`sensor.roborock_s8_battery` becomes `sensor.robot_vacuum_battery`. It only renames when the new
name is free.

## When something's missing

Nothing errors because a part isn't there. The two things that do have to be right are
`notify.mobile_app_phone`, which is how anything reaches you away from the Hub, and
`person.resident`, and the deploy says so when either is missing.

What Jarvis calls things is yours too. `[names]` in `house.toml` is what he says and listens for,
for the printers, the vacuum and the computer, and `voice.address` is how he addresses you.

For something this doesn't cover, a package of your own in `ha/config/packages/` in your house
folder gets laid over this repo's and deployed with the rest. Pick names that won't collide with
these, and if it switches lights, go through `script.light_set` so the arbiter knows about it.