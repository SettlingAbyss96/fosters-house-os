"""One thing out loud at a time (custom_components/house_control/say.py), against a satellite that refuses
a second announcement the way the real one does."""

import asyncio

import pytest

from homeassistant.exceptions import HomeAssistantError

TUESDAY = "2026-10-13"
SATELLITE = "assist_satellite.hub_500_voice_assist_satellite"
LAMP = "light.living_room_lamp"


class Satellite:
    """Talks until it's told it's finished"""

    def __init__(self, house):
        self.house, self.heard, self.talking = house, [], None
        house.hass.services.async_register("assist_satellite", "announce", self.announce)

    async def announce(self, call):
        if self.talking:
            raise HomeAssistantError
        self.talking = asyncio.Event()
        self.heard.append(call.data["message"])
        self.house.set(SATELLITE, "responding")
        await self.talking.wait()
        self.talking = None
        self.house.set(SATELLITE, "idle")

    async def finish(self):
        self.talking.set()
        await self.house.settle()


def say(house, message, **data):
    return house.hass.async_create_task(
        house.hass.services.async_call("house_control", "say", {"message": message, **data}, blocking=True))


async def test_two_at_once_are_said_one_after_the_other(house_at):
    house = await house_at(f"{TUESDAY} 17:00", {"input_select.house_mode": "Day"})
    satellite = Satellite(house)
    jobs = [say(house, m) for m in ("one", "two", "three")]
    await house.settle()
    assert satellite.heard == ["one"]
    await satellite.finish()
    assert satellite.heard == ["one", "two"], "the third waits for the second, not only for the first"
    await satellite.finish()
    await satellite.finish()
    assert satellite.heard == ["one", "two", "three"]
    await asyncio.gather(*jobs)


async def test_it_waits_for_jarvis_to_finish_with_you(house_at):
    house = await house_at(f"{TUESDAY} 17:00", {"input_select.house_mode": "Day"})
    satellite = Satellite(house)
    house.set(SATELLITE, "listening")
    job = say(house, "The laundry's done.")
    await house.settle()
    house.set(SATELLITE, "processing")
    await house.settle()
    assert satellite.heard == []
    house.set(SATELLITE, "idle")
    await house.settle()
    assert satellite.heard == ["The laundry's done."]
    await satellite.finish()
    await job


async def test_an_alarm_doesnt_wait_long(house_at):
    # stuck at listening, it's said anyway
    house = await house_at(f"{TUESDAY} 17:00", {"input_select.house_mode": "Day"})
    satellite = Satellite(house)
    house.set(SATELLITE, "listening")
    say(house, "Get up", wait=15)
    await house.advance(seconds=10, step=5)
    assert satellite.heard == []
    await house.advance(seconds=10, step=5)
    assert satellite.heard == ["Get up"]
    await satellite.finish()


async def test_one_that_never_got_its_turn_says_so(house_at):
    house = await house_at(f"{TUESDAY} 17:00", {"input_select.house_mode": "Day"})
    satellite = Satellite(house)
    say(house, "a very long story")
    await house.settle()
    late = say(house, "Get up", wait=15)
    await house.advance(seconds=20, step=5)
    with pytest.raises(HomeAssistantError, match="speaker was busy"):
        await late
    # and the ones after it still get theirs
    after = say(house, "later")
    await satellite.finish()
    assert satellite.heard == ["a very long story", "later"]
    await satellite.finish()
    await after


async def test_a_warm_lamp_stays_warm_in_the_morning(house_at):
    house = await house_at(f"{TUESDAY} 09:00", {"input_select.house_mode": "Morning"})
    house.job(LAMP, "warm")
    await house.run("lights_look", look="morning")
    await house.advance(minutes=3)
    assert house.attr(LAMP, "color_temp_kelvin") == pytest.approx(3000, abs=10)
    await house.run("lights_look", look="bright")
    assert house.attr(LAMP, "color_temp_kelvin") == pytest.approx(3000, abs=10), "Bright too"


async def test_a_white_someone_asked_for_stays(house_at):
    # "make the lamp warmer", and a minute later the blend was on its way back to 4000 K
    house = await house_at(f"{TUESDAY} 09:00", {"input_select.house_mode": "Morning", "input_text.lights_look": "morning"})
    await house.run("lights_look", look="morning")
    await house.advance(minutes=3)
    assert house.attr(LAMP, "color_temp_kelvin") == pytest.approx(4000, abs=20)
    await house.hass.services.async_call("light", "turn_on", {"entity_id": LAMP, "color_temp_kelvin": 3000}, blocking=True)
    await house.advance(minutes=5)
    assert house.attr(LAMP, "color_temp_kelvin") == pytest.approx(3000, abs=20)
    # a lamp back from a restart in its own white still isn't a person
    house.events.clear()
    house.report(LAMP, "on", house.level(LAMP), kelvin=4000)
    await house.settle()
    assert not [d for kind, d in house.events if kind == "light_manual"]
