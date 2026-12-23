"""What Jarvis can look up about the house (custom_components/house_control/lookup.py), and quiet for now."""

from homeassistant.core import Context
from homeassistant.helpers.llm import LLMContext, ToolInput, async_get_api
from homeassistant.setup import async_setup_component

from house import CONFIG

TUESDAY = "2026-10-13"
ALARM = {"input_boolean.car_charger_alarm": "on"}


async def tools(house, api="assist"):
    # the bench runs from its own folder, and the code to read is ours
    house.hass.config.config_dir = str(CONFIG)
    for domain in ("homeassistant", "llm"):
        assert await async_setup_component(house.hass, domain, {})
    await house.settle()
    who = LLMContext(platform="bench", context=Context(), language="en", assistant="conversation", device_id=None)
    got = await async_get_api(house.hass, api, who)
    return {t.name: t for t in got.tools}, got


async def use(house, tool, api="assist", **args):
    names, got = await tools(house, api)
    name = next(n for n in names if n.endswith(tool))
    # (not through got.async_call_tool, which wants the conversation integration's packages)
    result = await names[name].async_call(house.hass, ToolInput(tool_name=name, tool_args=args), got.llm_context)
    await house.settle()
    return getattr(result, "data", result)


async def test_he_knows_what_the_house_just_said(house_at):
    house = await house_at(f"{TUESDAY} 18:00", {"input_select.house_mode": "Evening"})
    await house.run("tell_resident", message="The washing's done.", phone=True)
    await house.advance(minutes=2)
    said = (await use(house, "what_happened"))["said"]
    assert len(said) == 1 and "The washing's done." in said[0]
    assert "out loud" in said[0] and "on the phone" in said[0]
    assert "washing" in str(await use(house, "what_happened", about="washing"))
    assert not (await use(house, "what_happened", about="vacuum"))["said"]


async def test_what_was_said_an_hour_ago_isnt_just_now(house_at):
    house = await house_at(f"{TUESDAY} 18:00", {"input_select.house_mode": "Evening"})
    await house.run("tell_resident", message="The washing's done.")
    await house.advance(minutes=70, step=300)
    assert not any("washing" in s for s in (await use(house, "what_happened"))["said"])
    assert any("washing" in s for s in (await use(house, "what_happened", minutes=120))["said"])


async def test_finding_and_reading_the_code(house_at):
    house = await house_at(f"{TUESDAY} 18:00")
    found = (await use(house, "__find", words="charger alarm"))["found"]
    assert "script.car_charger_alarm" in [f["id"] for f in found]
    first = await use(house, "__read", id="script.car_charger_alarm")
    assert "Rings until the car says it's unplugged" in first["code"]
    # the comment above it comes along, and so does what the file says about itself
    assert "A sign you're on it makes it quiet" in first["code"]
    assert "idle fees" in first["about"]
    assert first["part"].startswith("1 of ")
    assert (await use(house, "__read", id="script.car_charger_alarm", part=2))["code"] != first["code"]
    helper = await use(house, "__read", id="input_boolean.car_charger_alarm")
    assert "script.car_charger_alarm" in helper["used_by"]
    # nothing comes back big enough to fill a conversation
    assert len(str(first)) < 10000


async def test_every_automation_and_script_has_its_code(house_at):
    house = await house_at(f"{TUESDAY} 18:00")
    await tools(house)
    from custom_components.house_control import lookup as ours
    blocks, _ = await ours.code(house.hass)
    lost = [s.entity_id for s in house.hass.states.async_all(("automation", "script"))
            if ours.block_of(house.hass, blocks, s.entity_id) is None]
    assert not lost


async def test_where_people_are_stays_out_of_it(house_at):
    house = await house_at(f"{TUESDAY} 18:00", {"sensor.phone_geocoded_location": "1 Main Street"})
    assert "Main Street" not in str(await use(house, "__find", words="phone location"))
    for entity in ("sensor.phone_geocoded_location", "person.resident", "sensor.phone_ssid"):
        assert "error" in await use(house, "__read", id=entity)
        assert "error" in await use(house, "__history", id=entity)


async def test_the_journal_stays_out_of_it(house_at):
    house = await house_at(f"{TUESDAY} 18:00", {"input_text.hub_address": "192.0.2.10",
                                                "sensor.lately": ("3", {"facts": "Blue Cafe twice"})})
    house.set("sensor.places_patterns", "1", facts="Blue Cafe twice")
    house.replies["rest_command.journal_ask"] = {"status": 200, "content": {
        "ask": 7, "question": "How was the Blue Cafe?",
        "places": [{"name": "Blue Cafe", "kind": "cafe", "first": True, "minutes": 45}]}}
    house.replies["rest_command.journal_listen"] = {"status": 200, "content": {"text": "", "heard": False}}
    await house.hass.services.async_call("script", "turn_on", {"entity_id": "script.journal_ask", "variables": {"asked": True}}, blocking=True)
    await house.advance(minutes=1)
    assert house.said("How was the Blue Cafe?")
    heard = await use(house, "what_happened")
    assert "Blue Cafe" not in str(heard) and "for the journal" in str(heard["said"])
    for entity in ("sensor.lately", "sensor.places_patterns", "sensor.house_log", "input_text.home_wifi"):
        assert "error" in await use(house, "__read", id=entity), entity
    assert "Blue Cafe" not in str(await use(house, "__find", words="lately"))
    # its code is only code
    assert "How did it go?" in (await use(house, "__read", id="script.journal_ask"))["code"]


async def test_guests_dont_hear_what_went_to_the_phone(house_at):
    house = await house_at(f"{TUESDAY} 18:00", {"input_select.house_mode": "Evening"})
    await house.hass.services.async_call("input_boolean", "turn_on", {"entity_id": "input_boolean.guest_mode"}, blocking=True)
    await house.hass.services.async_call("notify", "mobile_app_phone", {"message": "Slept five hours."}, blocking=True)
    await house.settle()
    assert "five hours" not in str(await use(house, "what_happened"))
    await house.hass.services.async_call("input_boolean", "turn_off", {"entity_id": "input_boolean.guest_mode"}, blocking=True)
    assert "five hours" in str(await use(house, "what_happened"))


async def test_a_problem_goes_on_the_fix_list_with_what_was_going_on(house_at):
    house = await house_at(f"{TUESDAY} 18:00", {"input_select.house_mode": "Evening"})
    assert "error" in await use(house, "fix_list", problem="too many car alerts")
    house.set("todo.house_fixes", "0")
    house.hass.services.async_register("todo", "add_item", lambda call: house.calls.append(call))
    await house.run("tell_resident", message="The car's still plugged in.")
    await use(house, "fix_list", problem="too many car alerts", details="It was replugged.")
    [item] = house.called("todo.add_item")
    assert item.data["item"] == "too many car alerts"
    assert "It was replugged." in item.data["description"] and "still plugged in" in item.data["description"]


async def test_a_rehearsal_does_nothing(house_at):
    house = await house_at(f"{TUESDAY} 18:00", {"input_select.house_mode": "Evening"})
    house.set("todo.house_fixes", "0")
    house.hass.services.async_register("todo", "add_item", lambda call: house.calls.append(call))
    # for real: showing entities to an assistant writes their states again, over the bench's own
    await house.hass.services.async_call("input_select", "select_option",
                                         {"entity_id": "input_select.house_mode", "option": "Evening"}, blocking=True)
    await house.settle()
    house.forget()
    real, _ = await tools(house)
    pretend, _ = await tools(house, "rehearsal")
    assert set(real) == set(pretend)
    await use(house, "fix_list", api="rehearsal", problem="nothing")
    await use(house, "JarvisGoodnight", api="rehearsal")
    assert not house.calls and house.state("input_select.house_mode") == "Evening"
    # and looking things up still looks
    assert (await use(house, "__find", api="rehearsal", words="charger alarm"))["found"]


# -- quiet for now ------------------------------------------------------------------------------
async def quiet(house, **data):
    answer = await house.hass.services.async_call("script", "quiet_for_now", data, blocking=True, return_response=True)
    await house.settle()
    return answer["did"]


async def test_quiet_when_nothing_is_going(house_at):
    house = await house_at(f"{TUESDAY} 18:00")
    assert "nothing to stop" in await quiet(house, what="car")
    assert "nothing to stop" in await quiet(house, what="laundry")


async def test_quiet_stops_the_washing_reminder_for_this_load_only(house_at):
    house = await house_at(f"{TUESDAY} 17:00", {"input_select.house_mode": "Evening", "sensor.washer_current_status": "running"})
    house.set("sensor.washer_current_status", "end")
    await house.advance(minutes=50)
    assert house.said("still in the machine")
    house.forget()
    assert "No more about this load" in await quiet(house, what="laundry")
    await house.advance(minutes=60)
    assert not house.said("still in the machine")
    # the next load gets its own reminder
    house.set("sensor.washer_current_status", "running")
    await house.advance(minutes=5)
    house.set("sensor.washer_current_status", "end")
    await house.advance(minutes=50)
    assert house.said("still in the machine")


async def test_quiet_never_buys_the_charger_alarm_more_than_half_an_hour(house_at):
    house = await house_at(f"{TUESDAY} 18:00", ALARM)
    await quiet(house, what="car", minutes=300)
    left = house.attr("input_datetime.car_alarm_quiet_until", "timestamp") - house.now().timestamp()
    assert 29 * 60 <= left <= 31 * 60
