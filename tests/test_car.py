"""The car and idle fees (packages/car.yaml). A public charger bills by the minute once the car has
stopped charging and is still plugged in."""

TUESDAY = "2026-10-13"
DONE = "chargePurposeReachedAndNotConservationCharging"
# bed 9:40 PM, nudge 9:10 PM, up 5:25 AM
PLAN = ("2026-10-14T01:40:00+00:00", {"wake": "2026-10-14T09:25:00+00:00", "nudge_at": "2026-10-14T01:10:00+00:00"})


def charging(done_at: str, battery: int = 60) -> dict:
    return {"binary_sensor.car_plugged_in": "on", "sensor.car_charging_state": "charging",
            "sensor.car_battery": str(battery),
            "sensor.car_charging_done_at": (done_at, {"device_class": "timestamp"})}


def reminders(house):
    return [c for c in house.phoned() if c.data.get("title") == "Car" and c.data.get("message") != "clear_notification"]


async def test_a_finished_charge_still_plugged_in_keeps_reminding_until_its_unplugged(house_at):
    house = await house_at(f"{TUESDAY} 20:00", {"input_select.house_mode": "Evening", **charging("2026-10-14T03:00:00+00:00")})
    house.set("sensor.car_battery", "80")
    house.set("sensor.car_charging_state", DONE)
    await house.advance(seconds=10)
    assert len(reminders(house)) == 1
    assert "80%" in reminders(house)[0].data["message"]
    assert reminders(house)[0].data["data"]["push"]["interruption-level"] == "time-sensitive"
    assert house.said("done charging"), "home and up: out loud too"
    await house.advance(minutes=10)
    assert len(reminders(house)) == 2
    house.set("binary_sensor.car_plugged_in", "off")
    await house.advance(minutes=30)
    assert len(reminders(house)) == 2, "unplugged, so that's it"
    assert house.phoned("clear_notification")


async def test_plugged_in_without_a_session_is_left_alone(house_at):
    # plugged in, the session not started: no charge has ended, so no fee and nothing to say
    house = await house_at(f"{TUESDAY} 20:00", {"input_select.house_mode": "Evening", "binary_sensor.car_plugged_in": "on",
                                                "sensor.car_charging_state": "readyForCharging", "sensor.car_battery": "40"})
    house.set("sensor.car_charging_state", "notReadyForCharging")
    await house.advance(minutes=60)
    assert not reminders(house)


async def test_unplugged_and_snooze_from_the_notification(house_at):
    house = await house_at(f"{TUESDAY} 20:00", {"input_select.house_mode": "Evening", **charging("2026-10-14T03:00:00+00:00")})
    house.set("sensor.car_charging_state", DONE)
    await house.advance(seconds=10)
    house.hass.bus.async_fire("mobile_app_notification_action", {"action": "CAR_SNOOZE"})
    await house.advance(minutes=14)
    assert len(reminders(house)) == 1, "snoozed: nothing for 15 minutes from the tap"
    await house.advance(minutes=2)
    assert len(reminders(house)) == 2
    house.hass.bus.async_fire("mobile_app_notification_action", {"action": "CAR_UNPLUGGED"})
    await house.advance(minutes=1)
    house.set("binary_sensor.car_plugged_in", "off")           # the car agreeing, a minute later
    await house.advance(minutes=30)
    assert len(reminders(house)) == 2


async def test_the_cars_own_estimate_starts_it_before_the_fetch_does(house_at):
    # Audi's data comes every 15 minutes, so the car's estimate is the earlier sign
    house = await house_at(f"{TUESDAY} 20:00", {"input_select.house_mode": "Evening", **charging("2026-10-14T00:20:00+00:00", 78)})
    await house.advance(minutes=19)
    assert not reminders(house)
    await house.advance(minutes=2)
    assert len(reminders(house)) == 1
    assert "about now" in reminders(house)[0].data["message"]


async def test_at_night_its_the_phone_not_the_hub(house_at):
    house = await house_at("2026-10-14 02:00", {"input_select.house_mode": "Night", **charging("2026-10-14T09:00:00+00:00")})
    house.set("sensor.car_charging_state", DONE)
    await house.advance(seconds=10)
    assert len(reminders(house)) == 1
    assert not house.said("done charging")


async def test_still_charging_past_bedtime_gets_said_at_the_nudge(house_at):
    # done at 1:40 AM with bed at 9:40 PM: said at the nudge, while there's still time to unplug it
    house = await house_at(f"{TUESDAY} 21:00", {"input_select.house_mode": "Evening", "sensor.bedtime_plan": PLAN,
                                                **charging("2026-10-14T05:40:00+00:00")})
    await house.advance(minutes=9)
    assert not house.said("after bedtime")
    await house.advance(minutes=2)
    assert house.said("charging until 1:40, after bedtime")


async def test_the_morning_after_says_its_still_plugged_in(house_at):
    house = await house_at("2026-10-14 02:00", {"input_select.house_mode": "Night", **charging("2026-10-14T09:00:00+00:00")})
    house.set("sensor.car_charging_state", DONE)
    await house.advance(minutes=200)                      # the reminders give up after three hours
    house.forget()
    await house.run("house_mode_set", mode="Morning")
    await house.advance(seconds=10)
    assert house.said("finished charging at 2:00")


# -- the charger at home, with a time limit of its own --------------------------------------------
def at(local: str) -> tuple:
    """An input_datetime's state at `local` (the bench's October, UTC-4)"""
    from datetime import datetime, timedelta, timezone
    t = datetime.fromisoformat(local).replace(tzinfo=timezone(timedelta(hours=-4)))
    return (local.replace("T", " "), {"timestamp": t.timestamp()})


def on_the_home_charger(since: str, hours: float = 4, charging_since: str | None = None) -> dict:
    """Plugged in at home at `since`, with a limit of `hours` counted from the charge starting,
    at `charging_since` (the plug-in unless given)"""
    return {"input_number.car_home_charger_hours": str(hours), "person.resident": "home",
            "input_datetime.car_plugged_in_at": at(since),
            "input_datetime.car_charge_started_at": at(charging_since or since)}


async def test_plugged_in_at_home_says_when_it_has_to_come_off(house_at):
    # plugged in at 9:12 by the car's own report, which Home Assistant heard three minutes later
    house = await house_at(f"{TUESDAY} 21:15", {"input_select.house_mode": "Evening", "sensor.bedtime_plan": PLAN,
                                                "person.resident": "home", "input_number.car_home_charger_hours": "4",
                                                "binary_sensor.car_plugged_in": "off", "sensor.car_battery": "51"})
    house.set("sensor.car_last_update", "2026-10-14T01:12:00+00:00")
    house.set("sensor.car_charging_state", "charging")
    house.set("sensor.car_charging_done_at", ("2026-10-14T04:03:00+00:00", {"device_class": "timestamp"}))
    house.set("binary_sensor.car_plugged_in", "on")
    await house.advance(seconds=70)
    assert house.state("input_datetime.car_plugged_in_at") == "2026-10-13 21:12:00"
    await house.advance(seconds=10)
    assert house.state("input_datetime.car_charge_started_at") == "2026-10-13 21:12:00", "charging from the plug"
    told = [c for c in house.phoned() if c.data.get("title") == "Car"]
    assert len(told) == 1, "one message, the charge's"
    assert ("Charging started about 9:12. It should be done about 12:03, and it has to come off the charger then."
            in " ".join(told[0].data["message"].split())), "sitting there after the charge costs too"
    assert "after bedtime" in told[0].data["message"]
    assert "unplug by 12:03 AM" in house.attr("sensor.car_status", "line")


async def test_back_on_the_charger_the_next_day_starts_a_new_deadline_not_the_old_one(house_at):
    # on at 5:13 PM, out at 7:29, back on at 3:08 the next afternoon, inside the 24 hours the old
    # plug-in time counted for: it handed over its long-gone 9:13 deadline for a minute and the
    # backstop rang the moment the car went back on
    house = await house_at(f"{TUESDAY} 18:00", {"input_select.house_mode": "Evening", "sensor.car_battery": "60",
                                                "binary_sensor.car_plugged_in": "on",
                                                **on_the_home_charger("2026-10-13T17:13:00")})
    await house.advance(minutes=89)                       # 7:29
    house.set("binary_sensor.car_plugged_in", "off")
    await house.advance(minutes=5)
    assert house.state("sensor.car_unplug_by") == "unknown"
    await house.advance(minutes=1174, step=600)           # 3:08 PM the next day
    house.set("input_select.house_mode", "Day")
    house.forget()
    house.set("sensor.car_last_update", "2026-10-14T19:08:00+00:00")
    house.set("binary_sensor.car_plugged_in", "on")
    await house.advance(seconds=70)
    assert not house.said("its time is up")
    assert not house.phoned("its time is up")
    assert house.state("input_boolean.car_charger_alarm") == "off"
    told = [c for c in house.phoned() if c.data.get("title") == "Car"]
    assert len(told) == 1
    assert "Plugged in at 3:08. The charger's 4 hours start when it starts charging" in " ".join(told[0].data["message"].split())


def car_messages(house):
    return [c for c in house.phoned() if c.data.get("title") == "Car"]


def told(house, words: str) -> bool:
    return any(words in " ".join(str(c.data.get("message", "")).split()) for c in house.phoned())


async def test_back_from_a_dropout_in_the_middle_of_a_charge_the_plug_in_time_stays(house_at):
    house = await house_at(f"{TUESDAY} 18:00", {"input_select.house_mode": "Evening", "sensor.car_battery": "60",
                                                "binary_sensor.car_plugged_in": "on",
                                                **on_the_home_charger("2026-10-13T17:00:00")})
    house.set("binary_sensor.car_plugged_in", "unavailable")
    await house.advance(minutes=40)
    house.set("binary_sensor.car_plugged_in", "on")
    await house.advance(minutes=2)
    assert house.state("input_datetime.car_plugged_in_at") == "2026-10-13 17:00:00"
    assert not car_messages(house), "the same plug-in, nothing new to say"


async def test_plugged_in_while_the_car_was_out_of_sight_counts_from_when_it_was_lost(house_at):
    # Audi's side down from 2:00, the car parked at home at 1:00 and plugged in somewhere in there
    house = await house_at(f"{TUESDAY} 14:00", {"input_select.house_mode": "Day", "person.resident": "home",
                                                "input_number.car_home_charger_hours": "4", "sensor.car_battery": "51",
                                                "binary_sensor.car_plugged_in": "off"})
    house.set("sensor.car_story", "ok", now={"parked": {"at": "home", "since": "2026-10-13T13:00:00-04:00"}})
    house.set("binary_sensor.car_plugged_in", "unavailable")
    await house.advance(minutes=70)                       # 3:10
    house.set("binary_sensor.car_plugged_in", "on")
    await house.advance(seconds=70)
    assert house.state("input_datetime.car_plugged_in_at") == "2026-10-13 14:00:00"
    assert house.state("sensor.car_unplug_by") == "unknown", "plugged in and not charging is free"


# -- the charger's hours count from the charge starting, not the plug ------------------------------
async def test_plugged_in_and_not_charging_yet_has_no_deadline_until_it_starts(house_at):
    # on at 9:20, the car reporting at 9:20 and again at 11:30, charging in the 11:39 report
    house = await house_at(f"{TUESDAY} 21:20", {"input_select.house_mode": "Evening", "sensor.bedtime_plan": PLAN,
                                                "person.resident": "home", "input_number.car_home_charger_hours": "4",
                                                "binary_sensor.car_plugged_in": "off", "sensor.car_battery": "40",
                                                "sensor.car_charging_state": "notReadyForCharging"})
    house.set("sensor.car_last_update", "2026-10-14T01:20:00+00:00")
    house.set("sensor.car_charging_state", "readyForCharging")
    house.set("binary_sensor.car_plugged_in", "on")
    await house.advance(minutes=130, step=60)             # 11:30
    assert house.state("sensor.car_unplug_by") == "unknown"
    assert told(house, "Plugged in at 9:20. The charger's 4 hours start when it starts charging")
    assert house.state("input_boolean.car_charger_alarm") == "off"
    house.set("sensor.car_last_update", "2026-10-14T03:30:00+00:00")
    await house.advance(minutes=9)                        # 11:39
    house.forget()
    house.set("sensor.car_last_update", "2026-10-14T03:39:00+00:00")
    house.set("sensor.car_charging_done_at", ("2026-10-14T08:58:00+00:00", {"device_class": "timestamp"}))
    house.set("sensor.car_charging_state", "charging")
    await house.advance(seconds=75, step=5)
    assert house.state("input_datetime.car_charge_started_at") == "2026-10-13 23:30:00", "the report before, the earliest"
    assert told(house, "Charging started about 11:30. The charger stops it at 3:30, its 4 hours, before it's done "
                       "(it would need until about 4:58), and it has to come off the charger then.")
    assert not house.phoned("Did it start just now"), "nine minutes between reports is close enough"


async def test_a_charge_that_ends_first_is_the_deadline(house_at):
    # charging from 9:00 and done at 11:10, inside the 4 hours: sitting there after it isn't free
    house = await house_at(f"{TUESDAY} 23:00", {"input_select.house_mode": "Evening",
                                                **charging("2026-10-14T03:10:00+00:00"),
                                                **on_the_home_charger("2026-10-13T21:00:00")})
    assert house.state("sensor.car_unplug_by") == "2026-10-14T03:10:00+00:00"
    await house.advance(minutes=10)
    house.set("sensor.car_charging_state", "chargePurposeReachedAndNotConservationCharging")
    await house.advance(minutes=2)
    assert house.state("sensor.car_unplug_by") == "2026-10-14T03:10:00+00:00"
    assert house.said("its time is up"), "the backstop, at the end of the charge"


async def test_still_charging_past_its_estimate_is_no_deadline_yet(house_at):
    # Audi said 11:10 and it went on charging. Nothing's billed during a charge, so nothing until it's
    # done, and then the grace counts from the car's report, not from when it got here 11 minutes later
    house = await house_at(f"{TUESDAY} 22:40", {"input_select.house_mode": "Evening", "input_number.car_home_charger_grace": "20",
                                                **charging("2026-10-14T03:10:00+00:00"),
                                                **on_the_home_charger("2026-10-13T21:00:00")})
    await house.advance(minutes=72, step=60)              # 11:52, 42 minutes past the estimate
    assert not reminders(house), "still charging: no reminder off the estimate"
    assert not alarms(house) and not house.said("its time is up")
    house.set("sensor.car_last_update", "2026-10-14T03:41:00+00:00")
    house.set("sensor.car_charging_state", DONE)
    await house.advance(seconds=10)
    assert house.state("input_datetime.car_charge_done_at") == "2026-10-13 23:41:00"
    assert "The idle fees start at 12:01." in reminders(house)[0].data["message"], "the reminder's, ahead of the alarm"
    await house.advance(minutes=5)                        # 11:57, five minutes from the fees
    assert alarms(house)


async def out_and_back(house, minutes: int = 5):
    for _ in range(2):
        house.set("binary_sensor.front_door", "on")
        await house.advance(seconds=5)
        house.set("binary_sensor.front_door", "off")
        await house.advance(minutes=minutes)


async def test_out_to_unplug_it_waits_for_the_car_to_catch_up(house_at):
    # out at 8:01 and back at 8:06, and the car's report saying so lands at 8:17
    house = await house_at(f"{TUESDAY} 20:00", {"input_select.house_mode": "Evening", "binary_sensor.front_door": "off",
                                                **charging("2026-10-14T03:00:00+00:00")})
    house.set("sensor.car_charging_state", DONE)
    await house.advance(minutes=1)
    await out_and_back(house)
    await house.advance(minutes=6)                        # 8:17
    assert len(reminders(house)) == 1, "no \"still plugged in\" off data from before I got there"
    assert house.called("button.press", entity_id="button.car_refresh")
    house.set("binary_sensor.car_plugged_in", "off")
    house.set("sensor.car_last_update", "2026-10-14T00:12:00+00:00")
    await house.advance(minutes=1)
    assert len(reminders(house)) == 1
    assert house.phoned("clear_notification")


async def test_out_and_back_with_it_still_in_says_so(house_at):
    house = await house_at(f"{TUESDAY} 20:00", {"input_select.house_mode": "Evening", "binary_sensor.front_door": "off",
                                                **charging("2026-10-14T03:00:00+00:00")})
    house.set("sensor.car_charging_state", DONE)
    await house.advance(minutes=1)
    await out_and_back(house)
    house.set("sensor.car_last_update", "2026-10-14T00:09:00+00:00")   # a fresh report, still plugged in
    await house.advance(seconds=30)
    assert "You were out, but the car still says it's plugged in." in reminders(house)[-1].data["message"]
    await out_and_back(house)
    await house.advance(minutes=15)                       # and this time the car doesn't answer
    assert "hasn't sent anything since you went out" in reminders(house)[-1].data["message"]


async def test_a_charge_that_starts_long_after_the_last_report_asks_and_just_now_moves_it(house_at):
    # plugged in at 9:00 and the car asleep until it shows charging at 3:10: it could have started
    # any time in between, so it counts from 9:00 (out by 1:00, already gone) and asks
    house = await house_at(f"{TUESDAY} 15:09", {"input_select.house_mode": "Day", "person.resident": "home",
                                                "input_number.car_home_charger_hours": "4", "sensor.car_battery": "51",
                                                "input_number.car_home_charger_grace": "20",
                                                "binary_sensor.car_plugged_in": "on",
                                                "sensor.car_charging_state": "readyForCharging",
                                                "sensor.car_last_update": "2026-10-13T13:00:00+00:00",
                                                "input_datetime.car_plugged_in_at": at("2026-10-13T09:00:00")})
    await house.advance(minutes=1)                        # 3:10
    house.set("sensor.car_last_update", "2026-10-13T19:10:00+00:00")
    house.set("sensor.car_charging_state", "charging")
    await house.advance(seconds=75, step=5)
    assert house.state("input_datetime.car_charge_started_at") == "2026-10-13 09:00:00"
    assert told(house, "It started charging sometime between 9:00 and 3:10, so I'm counting from 9:00. "
                       "The charger stops it at 1:00, its 4 hours, and it has to come off the charger then.")
    assert told(house, "Did it start just now?")
    assert house.said("its time is up"), "counting from 9:00 until it's told otherwise"
    house.forget()
    house.hass.bus.async_fire("mobile_app_notification_action", {"action": "CAR_CHARGE_JUST_NOW"})
    await house.advance(seconds=30, step=5)
    assert house.state("input_datetime.car_charge_started_at") == "2026-10-13 15:10:00"
    assert told(house, "Counting from 3:10 then, so it has to come off the charger by 7:10")
    await house.advance(minutes=20)
    assert house.state("input_boolean.car_charger_alarm") == "off"
    assert not house.said("Unplug it") and not house.said("come off the charger by"), "and the alarm the early count started has stopped"


async def test_back_from_a_dropout_in_the_middle_of_a_charge_the_start_stays(house_at):
    house = await house_at(f"{TUESDAY} 18:00", {"input_select.house_mode": "Evening",
                                                **charging("2026-10-14T03:00:00+00:00"),
                                                **on_the_home_charger("2026-10-13T17:00:00", charging_since="2026-10-13T17:20:00")})
    house.set("sensor.car_charging_state", "unavailable")
    await house.advance(minutes=40)
    house.set("sensor.car_charging_state", "charging")
    await house.advance(minutes=2)
    assert house.state("input_datetime.car_charge_started_at") == "2026-10-13 17:20:00"
    assert not car_messages(house), "the same charge, nothing new to say"


async def test_charging_through_a_restart_counts_from_the_plug_in_and_asks(house_at):
    house = await house_at(f"{TUESDAY} 15:10", {"input_select.house_mode": "Day", "person.resident": "home",
                                                "input_number.car_home_charger_hours": "4", "sensor.car_battery": "51",
                                                "binary_sensor.car_plugged_in": "on", "sensor.car_charging_state": "charging",
                                                "input_datetime.car_plugged_in_at": at("2026-10-13T14:40:00")})
    await house.hass.services.async_call("automation", "trigger", {"entity_id": "automation.car_charging_started",
                                                                   "skip_condition": False})
    await house.advance(seconds=75, step=5)
    assert house.state("input_datetime.car_charge_started_at") == "2026-10-13 14:40:00"
    assert told(house, "It started charging sometime between 2:40 and 3:10")


async def test_plugged_in_somewhere_else_has_no_deadline(house_at):
    house = await house_at(f"{TUESDAY} 13:00", {"input_select.house_mode": "Day", "person.resident": "not_home",
                                                "input_number.car_home_charger_hours": "4",
                                                "binary_sensor.car_plugged_in": "off", "sensor.car_battery": "51"})
    house.set("binary_sensor.car_plugged_in", "on")
    await house.advance(seconds=70)
    assert house.state("sensor.car_unplug_by") == "unknown"
    assert not [c for c in house.phoned() if c.data.get("title") == "Car"]


def alarms(house):
    """The alarm's rounds on the phone, not its quiet notes"""
    return [c for c in house.phoned() if c.data.get("data", {}).get("tag") == "car_alarm"
            and c.data.get("message") != "clear_notification"
            and c.data["data"].get("push", {}).get("interruption-level") != "passive"]


async def test_the_charger_time_running_out_reminds_then_rings_until_the_car_says_its_unplugged(house_at):
    # charging from 5 PM with 4 hours and 20 minutes' grace, so the session ends at 9 and the fees
    # start at 9:20. A movie on: the reminder at 8:45 is the phone's, the alarm at 9:15 is out loud
    house = await house_at(f"{TUESDAY} 20:00", {"input_select.house_mode": "Movie", **charging("2026-10-14T03:00:00+00:00"),
                                                **on_the_home_charger("2026-10-13T17:00:00"),
                                                "input_number.car_home_charger_grace": "20"})
    await house.advance(minutes=44)                       # 8:44
    assert not reminders(house)
    await house.advance(minutes=2)                        # 8:46
    assert "minutes left on the charger, the car has to be unplugged by 9:00" in reminders(house)[0].data["message"]
    await house.advance(minutes=28)                       # 9:14
    assert not alarms(house), "no alarm while there's still grace to spare"
    await house.advance(minutes=2)                        # 9:16
    assert house.said("The charger's time ran out at 9:00. The idle fees start at 9:20")
    assert alarms(house)[0].data["data"]["push"]["sound"]["critical"] == 1, "5 minutes from the fees: critical from the first"
    await house.advance(minutes=3)                        # the next round, 3 minutes on
    assert len(alarms(house)) == 2
    assert house.called("media_player.volume_set", volume_level=1.0)
    # "On my way": ten quiet minutes, then the car's asked, and it still says plugged in
    house.hass.bus.async_fire("mobile_app_notification_action", {"action": "CAR_ON_MY_WAY"})
    await house.advance(minutes=11)
    assert len(alarms(house)) == 2, "quiet while I'm on my way"
    await house.advance(minutes=3)
    assert len(alarms(house)) == 3, "and back when the car still says it's in"
    n = len(alarms(house))
    house.set("binary_sensor.car_plugged_in", "off")
    await house.advance(minutes=30)
    assert len(alarms(house)) == n, "the car says it's out, so that's it"
    assert house.phoned("clear_notification") and house.phoned("Unplugged at")
    assert house.state("input_boolean.car_charger_alarm") == "off"


async def the_session_ran_out(house_at):
    """Charging from 5 PM, the charger ends it at 9, and the alarm's going since 9:15. It's 9:16"""
    house = await house_at(f"{TUESDAY} 20:58", {"input_select.house_mode": "Evening", **charging("2026-10-14T03:00:00+00:00"),
                                                **on_the_home_charger("2026-10-13T17:00:00"),
                                                "input_number.car_home_charger_grace": "20"})
    await house.advance(minutes=3)
    house.set("sensor.car_last_update", "2026-10-14T01:00:30+00:00")
    house.set("sensor.car_charging_state", "readyForCharging")
    await house.advance(minutes=15)
    assert house.state("input_datetime.car_charge_done_at") == "2026-10-13 21:00:30"
    assert alarms(house) and house.state("input_boolean.car_charger_alarm") == "on"
    house.forget()
    return house


async def test_out_and_straight_back_in_is_a_new_session_even_if_no_report_saw_it(house_at):
    # the plug never reads off. All the car ever says is that it's charging again
    house = await the_session_ran_out(house_at)
    house.set("sensor.car_last_update", "2026-10-14T01:16:30+00:00")   # still nothing at 9:16:30
    await house.advance(minutes=8)
    house.set("sensor.car_last_update", "2026-10-14T01:24:00+00:00")
    house.set("sensor.car_charging_state", "charging")
    await house.advance(seconds=80, step=5)
    assert house.state("input_datetime.car_charge_started_at") == "2026-10-13 21:16:30", "the last report before it"
    assert house.state("input_datetime.car_plugged_in_at") == "2026-10-13 21:16:30"
    assert told(house, "The car's on a new session. Charging started about 9:16.")
    assert house.state("input_boolean.car_charger_alarm") == "off"
    house.forget()
    await house.advance(minutes=200, step=60)             # 12:45
    assert not alarms(house) and not house.said("its time is up")
    await house.advance(minutes=48, step=30)              # 1:33, past 1:16 and 15 of its 20 minutes
    assert alarms(house), "and the new session's own time still rings"


async def test_a_charge_that_ended_early_and_goes_on_keeps_its_count(house_at):
    # an hour in it stops and starts again. That can be the same session, so the 4 hours don't start over
    house = await house_at(f"{TUESDAY} 18:00", {"input_select.house_mode": "Evening", **charging("2026-10-14T03:00:00+00:00"),
                                                **on_the_home_charger("2026-10-13T17:00:00")})
    house.set("sensor.car_charging_state", "readyForCharging")
    await house.advance(minutes=5)
    assert reminders(house)
    house.set("sensor.car_charging_state", "charging")
    await house.advance(minutes=2)
    assert house.state("input_datetime.car_charge_started_at") == "2026-10-13 17:00:00"
    house.forget()
    await house.advance(minutes=60)
    assert not reminders(house), "charging again, so nothing about it being done"


async def test_plugged_back_in_from_the_alarm_stops_it_and_the_car_agrees(house_at):
    house = await the_session_ran_out(house_at)
    house.hass.bus.async_fire("mobile_app_notification_action", {"action": "CAR_PLUGGED_BACK_IN"})
    await house.advance(seconds=20, step=5)
    assert house.state("input_datetime.car_charge_started_at") >= "2026-10-13 21:00:31", "after the old one's end"
    assert house.state("input_boolean.car_charger_alarm") == "off"
    assert told(house, "A new session, counting from 9:0")
    assert house.called("button.press", entity_id="button.car_refresh")
    started = house.state("input_datetime.car_charge_started_at")
    await house.advance(minutes=5)
    house.set("sensor.car_last_update", "2026-10-14T01:20:00+00:00")
    house.set("sensor.car_charging_state", "charging")
    await house.advance(minutes=2)
    assert told(house, "The car's charging")
    assert house.state("input_datetime.car_charge_started_at") == started
    await house.advance(minutes=60)
    assert not alarms(house) and not house.said("its time is up")


async def test_plugged_back_in_but_not_charging_brings_the_old_count_and_the_alarm_back(house_at):
    house = await the_session_ran_out(house_at)
    house.hass.bus.async_fire("mobile_app_notification_action", {"action": "CAR_PLUGGED_BACK_IN"})
    await house.advance(minutes=5)
    house.set("sensor.car_last_update", "2026-10-14T01:20:00+00:00")
    await house.advance(minutes=10)
    assert not alarms(house), "the charge gets a while to start"
    await house.advance(minutes=8)                        # 9:39
    assert told(house, "it isn't charging, so I'm back to counting the session before")
    assert house.state("input_datetime.car_charge_started_at") == "2026-10-13 17:00:00"
    assert alarms(house)


async def test_the_old_charges_end_landing_after_i_said_it_doesnt_end_the_new_one(house_at):
    # said at 9:04, and the report with the old charge ending at 9:00 only lands at 9:06
    house = await house_at(f"{TUESDAY} 21:04", {"input_select.house_mode": "Evening", **charging("2026-10-14T03:00:00+00:00"),
                                                **on_the_home_charger("2026-10-13T17:00:00"),
                                                "input_number.car_home_charger_grace": "20",
                                                "sensor.car_last_update": "2026-10-14T00:50:00+00:00"})
    house.hass.bus.async_fire("mobile_app_notification_action", {"action": "CAR_PLUGGED_BACK_IN"})
    await house.advance(minutes=2)
    house.set("sensor.car_last_update", "2026-10-14T01:00:00+00:00")
    house.set("sensor.car_charging_state", "readyForCharging")
    await house.advance(minutes=4)
    house.set("sensor.car_last_update", "2026-10-14T01:09:00+00:00")
    house.set("sensor.car_charging_state", "charging")
    await house.advance(minutes=2)
    assert house.state("input_datetime.car_charge_started_at") == "2026-10-13 21:00:01"
    house.forget()
    await house.advance(minutes=60)
    assert not alarms(house) and not reminders(house)


async def test_saying_its_plugged_back_in_counts_too(house_at):
    house = await the_session_ran_out(house_at)
    assert "new session" in await house.ask("CarPluggedBackIn")
    await house.advance(seconds=20, step=5)
    assert house.state("input_boolean.car_charger_alarm") == "off"
    house.set("binary_sensor.car_plugged_in", "off")
    await house.advance(seconds=20, step=5)
    assert "hasn't told me it's plugged in" in await house.ask("CarPluggedBackIn")


async def test_saying_its_unplugged_quiets_the_alarm_and_asks_the_car(house_at):
    house = await the_session_ran_out(house_at)
    assert "checking with the car" in await house.ask("CarUnplugged")
    assert house.called("button.press")
    house.forget()
    await house.advance(minutes=12)
    assert not alarms(house)
    # the car never agrees, so it isn't believed forever
    await house.advance(minutes=10)
    assert alarms(house)


async def test_leave_it_stops_the_reminders_for_this_charge(house_at):
    house = await house_at(f"{TUESDAY} 20:00", {"input_select.house_mode": "Evening", **charging("2026-10-14T03:00:00+00:00")})
    house.set("sensor.car_charging_state", "readyForCharging")
    await house.advance(minutes=1)
    assert len(reminders(house)) == 1
    answer = await house.hass.services.async_call("script", "quiet_for_now", {"what": "car"}, blocking=True, return_response=True)
    assert "No more reminders" in answer["did"]
    house.forget()
    await house.advance(minutes=30)
    assert not reminders(house)


async def test_a_public_charge_going_again_stops_the_reminders(house_at):
    house = await house_at(f"{TUESDAY} 20:00", {"input_select.house_mode": "Evening", **charging("2026-10-14T03:00:00+00:00")})
    house.set("sensor.car_charging_state", "readyForCharging")
    await house.advance(minutes=1)
    assert len(reminders(house)) == 1
    assert "Plugged back in" in [a["title"] for a in reminders(house)[0].data["data"]["actions"]]
    house.set("sensor.car_charging_state", "charging")
    await house.advance(minutes=30)
    assert len(reminders(house)) == 1
    assert house.phoned("clear_notification")


async def test_at_night_the_charger_alarm_rings_through(house_at):
    house = await house_at(f"{TUESDAY} 21:10", {"input_select.house_mode": "Night", **charging("2026-10-14T03:00:00+00:00"),
                                                **on_the_home_charger("2026-10-13T17:00:00"),
                                                "input_number.car_home_charger_grace": "20"})
    await house.advance(minutes=6)                        # 9:16, 5 minutes before the fees
    assert house.said("The charger's time ran out at 9:00. The idle fees start at 9:20")
    assert house.called("media_player.volume_set", volume_level=1.0)
    assert alarms(house)[0].data["data"]["push"]["sound"]["critical"] == 1, "asleep: critical from the first"


async def test_at_night_nothing_wakes_you_before_the_alarm(house_at):
    house = await house_at(f"{TUESDAY} 20:30", {"input_select.house_mode": "Night", **charging("2026-10-14T03:00:00+00:00"),
                                                **on_the_home_charger("2026-10-13T17:00:00"),
                                                "input_number.car_home_charger_grace": "20"})
    await house.advance(minutes=44)                       # 9:14
    assert not house.said("charger") and not reminders(house), "not at 8:30, 8:45 or 9:00"


async def test_the_backstop_rings_when_the_alarm_never_started(house_at):
    # Home Assistant came up at 8:58 with the alarm's moment already gone by and nothing running
    house = await house_at(f"{TUESDAY} 20:58", {"input_select.house_mode": "Evening", **charging("2026-10-14T03:00:00+00:00"),
                                                **on_the_home_charger("2026-10-13T17:00:00")})
    await house.advance(minutes=3)                        # 9:01
    assert house.said("The car's still on the charger and its time is up")
    assert house.said("the idle fees have been running since 9:00"), "and the alarm going again, with no grace set"


# a night it was built from: plugged in at 8:52, so out by 12:52 and fees from 1:12, asleep with
# the lamp on by 11:40 without the house going to Night. The alarm's at 1:07
ASLEEP_IN_CALM = {"input_select.house_mode": "Calm", "input_boolean.phone_on_charger": "on",
                  "binary_sensor.phone_on_home_wifi": "on", "binary_sensor.front_door": "off",
                  "sensor.phone_audio_output": "Built-in Speaker", "input_number.car_home_charger_grace": "20",
                  **charging("2026-10-14T05:33:00+00:00"), **on_the_home_charger("2026-10-13T20:52:00")}


async def asleep_until_the_alarm(house_at):
    house = await house_at(f"{TUESDAY} 23:40", ASLEEP_IN_CALM)
    house.set("sensor.last_sign_of_life", house.now().isoformat())
    await house.settle()
    await house.advance(minutes=86, step=60)              # 1:06
    house.forget()
    await house.advance(minutes=1)                        # 1:07
    return house


async def test_asleep_without_night_the_charger_alarm_still_wakes_you(house_at):
    house = await asleep_until_the_alarm(house_at)
    assert house.said("The charger's time ran out at 12:52. The idle fees start at 1:12")
    assert alarms(house)[0].data["data"]["push"]["sound"]["critical"] == 1, "asleep: critical from the first"
    assert house.level("light.bedroom_light") == 100, "and the bedroom lights, Night or not"
    await house.advance(minutes=3)
    assert len(alarms(house)) == 2, "every 3 minutes while you sleep"


async def test_on_your_way_it_keeps_quiet_and_asks_the_car(house_at):
    house = await asleep_until_the_alarm(house_at)
    await house.advance(minutes=1)                        # 1:08, awake
    n = len(alarms(house))
    house.set("input_boolean.phone_on_charger", "off")
    await house.advance(seconds=30)
    assert house.phoned("Quiet till 1:14")
    await house.advance(minutes=1)                        # out of the door
    house.set("binary_sensor.front_door", "on")
    await house.advance(seconds=5)
    house.set("binary_sensor.front_door", "off")
    await house.advance(minutes=1)
    house.set("binary_sensor.phone_on_home_wifi", "off")
    await house.advance(minutes=3)                        # in the car
    house.set("sensor.phone_audio_output", "CarPlay")
    await house.advance(seconds=30)
    assert house.called("button.press", entity_id="button.car_refresh"), "in the car, so ask it"
    await house.advance(minutes=3)                        # past 1:12 and both of the backstop's moments
    assert len(alarms(house)) == n, "nothing at you on the way or at the car"
    assert not house.said("its time is up"), "the backstop keeps the quiet too"
    house.set("binary_sensor.car_plugged_in", "off")
    await house.advance(seconds=30)
    assert house.phoned("Unplugged at")
    assert house.state("input_boolean.car_charger_alarm") == "off"


async def test_out_and_back_without_unplugging_rings_again(house_at):
    house = await asleep_until_the_alarm(house_at)
    house.set("binary_sensor.front_door", "on")           # 12:22, straight out
    await house.advance(seconds=5)
    house.set("binary_sensor.front_door", "off")
    await house.advance(minutes=10)
    n = len(alarms(house))
    house.set("binary_sensor.front_door", "on")           # 12:32, back in, cable only unlocked
    await house.advance(seconds=5)
    house.set("binary_sensor.front_door", "off")
    await house.advance(minutes=3)                        # back means the car's asked, and it's still in
    assert len(alarms(house)) > n
    assert "The car still says it's plugged in." in alarms(house)[-1].data["message"]
    m = len(alarms(house))
    house.set("binary_sensor.front_door", "on")           # and the door doesn't buy any more quiet
    await house.advance(seconds=5)
    house.set("binary_sensor.front_door", "off")
    await house.advance(minutes=4)
    assert len(alarms(house)) > m


async def test_going_to_bed_with_the_charger_time_still_ahead_gets_said_out_loud(house_at):
    house = await house_at(f"{TUESDAY} 22:00", {"input_select.house_mode": "Evening", **charging("2026-10-14T04:03:00+00:00"),
                                                **on_the_home_charger("2026-10-13T20:46:00")})
    await house.run("house_mode_set", mode="Night")
    await house.advance(seconds=10)
    assert house.said("it has to come off when it finishes charging, about 12:03")
    assert house.phoned("Unplug it before you sleep")


# -- the rest of the car: snapshots to the Hub, the status, the watchdog, bedtime -------------------
PARKED = {"sensor.car_battery": "67", "sensor.car_range": ("107", {"unit_of_measurement": "mi"}),
          "sensor.car_odometer": ("46396", {"unit_of_measurement": "mi"}), "binary_sensor.car_plugged_in": "off",
          "sensor.car_charging_state": "notReadyForCharging", "binary_sensor.car_unlocked": "off",
          "input_text.hub_address": "192.0.2.10",
          "weather.forecast_home": ("cloudy", {"temperature": 41, "temperature_unit": "°F"})}
TRIP = ("2026-10-13T17:36:53+00:00", {"tripID": 3076964103, "mileage": 23, "traveltime": 33,
                                      "averageElectricEngineConsumption": 27.0, "averageSpeed": 41, "startMileage": 74644,
                                      "device_class": "timestamp"})


async def test_one_snapshot_to_the_hub_for_a_fetch_that_changes_a_dozen_things(house_at):
    house = await house_at(f"{TUESDAY} 13:00", {"input_select.house_mode": "Day", **PARKED})
    house.forget()
    house.set("sensor.car_battery", "60")
    house.set("sensor.car_odometer", ("46410", {"unit_of_measurement": "mi"}))
    house.set("sensor.car_trip", TRIP)
    await house.advance(seconds=60)
    sent = house.called("rest_command.journal_car")
    assert len(sent) == 1, "the integration changes them all at once; one snapshot for the lot"
    car = sent[0].data["car"]
    assert car["soc"] == 60 and car["odo"] == 46410 and car["units"] == "mi" and car["plug"] is False and car["locked"] is True
    assert car["trip"]["id"] == 3076964103 and car["trip"]["kwh100"] == 27.0 and car["trip"]["start_km"] == 74644
    assert car["temp"] == 41 and car["tunit"] == "°F"


async def test_no_car_data_nothing_sent(house_at):
    house = await house_at(f"{TUESDAY} 13:00", {"input_select.house_mode": "Day", **PARKED, "sensor.car_battery": "unavailable"})
    house.forget()
    await house.advance(minutes=70)
    assert not house.called("rest_command.journal_car")


async def test_the_status_says_what_its_doing(house_at):
    house = await house_at(f"{TUESDAY} 13:00", {"input_select.house_mode": "Day", **PARKED,
                                                "sensor.car_story": ("2026-10-13T13:00", {"now": {"parked": {"at": "Work", "since": "2026-10-13T09:00-04:00"}}})})
    assert house.state("sensor.car_status") == "Parked"
    assert house.attr("sensor.car_status", "line") == "67% · 107 mi · Work"
    assert house.attr("sensor.car_status", "spoken").strip() == "The car's at 67 percent, about 107 miles, parked at Work."
    house.set("binary_sensor.car_plugged_in", "on")
    house.set("sensor.car_charging_state", "charging")
    house.set("sensor.car_charging_done_at", ("2026-10-13T22:40:00+00:00", {"device_class": "timestamp"}))
    await house.settle()
    assert house.state("sensor.car_status") == "Charging"
    assert "done 6:40 PM" in house.attr("sensor.car_status", "line")


async def test_a_dead_connection_gets_reloaded_after_half_an_hour_and_then_hourly(house_at):
    house = await house_at(f"{TUESDAY} 13:00", {"input_select.house_mode": "Day", **PARKED})
    # Home Assistant's own reload is there on the bench, so it's swapped for one that only counts
    reloads = []
    house.hass.services.async_register("homeassistant", "reload_config_entry", lambda call: reloads.append(call.data))
    house.set("sensor.car_battery", "unavailable")
    await house.advance(minutes=29)
    assert not reloads, "a restart takes it away for a minute or two"
    await house.advance(minutes=2)
    assert len(reloads) == 1
    await house.advance(minutes=60)
    assert len(reloads) == 2
    house.set("sensor.car_battery", "66")
    await house.advance(minutes=120)
    assert len(reloads) == 2


async def test_unlocked_at_bedtime_once(house_at):
    house = await house_at(f"{TUESDAY} 21:00", {"input_select.house_mode": "Evening", "sensor.bedtime_plan": PLAN, **PARKED,
                                                "binary_sensor.car_unlocked": "on", "binary_sensor.car_windows_open": "on"})
    await house.advance(minutes=11)
    told = [c for c in house.phoned() if c.data.get("title") == "Car"]
    assert len(told) == 1 and "a window open, and it's unlocked" in told[0].data["message"]
    await house.run("house_mode_set", mode="Night")
    await house.advance(minutes=5)
    assert len([c for c in house.phoned() if c.data.get("title") == "Car"]) == 1, "once a night"


async def test_not_enough_for_tomorrow_at_the_nudge(house_at):
    story = ("2026-10-13T21:00", {"units": {"dist": "mi"}, "usual": {"tomorrow": 27.4, "enough_for_tomorrow": False}})
    house = await house_at(f"{TUESDAY} 21:00", {"input_select.house_mode": "Evening", "sensor.bedtime_plan": PLAN, **PARKED,
                                                "sensor.car_battery": "14", "sensor.car_range": ("22", {"unit_of_measurement": "mi"}),
                                                "sensor.car_story": story})
    await house.advance(minutes=11)
    assert house.said("The car's at 14%, about 22 mi. A usual Wednesday is 27 mi, so it wants a charge before you go.")


async def test_plenty_for_tomorrow_nothing_said(house_at):
    story = ("2026-10-13T21:00", {"units": {"dist": "mi"}, "usual": {"tomorrow": 27.4, "enough_for_tomorrow": True}})
    house = await house_at(f"{TUESDAY} 21:00", {"input_select.house_mode": "Evening", "sensor.bedtime_plan": PLAN, **PARKED,
                                                "sensor.car_story": story})
    await house.advance(minutes=30)
    assert not [c for c in house.phoned() if c.data.get("title") == "Car"]
