"""What Jarvis can look up about the house itself, as tools next to Home Assistant's own. Home
Assistant finds them by the name of the file next to this one, which only points here, and adds them
to everything an agent gets.

He can see what the house said and did, find anything in it by name, read the code behind it with
its last runs, and look at its history. He can't change any of it. An agent that mishears one word in
ten has no business editing automations, so a problem goes on the fix list (todo.house_fixes) with
what the house was doing at the time, and I read it at a keyboard. Acting on the house stays with the
scripts and intents he's shown.

The four tools cost a few hundred tokens a question, and the code only when he asks for it.

Rehearsal is a second set with the same tools where nothing happens: looking works, and anything that
would act says it did. tools/rehearse.py tries prompts and models on it."""

from __future__ import annotations

import json
import pathlib
import re
from datetime import datetime, timedelta
from typing import Any

import probatio

from homeassistant.components.homeassistant.exposed_entities import async_should_expose
from homeassistant.components.llm import LLMTools
from homeassistant.core import HomeAssistant, State, callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers import intent
from homeassistant.helpers.llm import (LLM_API_ASSIST, API, APIInstance, LLMContext, Tool, ToolAnnotations, ToolInput, ToolResult,
                                       async_get_api, async_register_api)
from homeassistant.util import dt as dt_util

from . import source
from .diary import Diary, clock

DOMAIN = "house_control"
DIARY = f"{DOMAIN}_diary"
FIXES = "todo.house_fixes"

# where people are and have been, the journal and what's built from it, pictures and addresses. docs/privacy.md
# promises none of it goes out, so it stays out unless the deploy shows it to him by name. (An automation or a
# script by one of these names is only code)
PRIVATE = re.compile(r"(person|device_tracker|zone|camera|image|geo_location|calendar|notify)\.|(sensor|binary_sensor)\.phone_"
                     r"|.*(geocoded|location|places|journal|researcher|lately|sleep_log|house_log|car_trip|car_story|trip_user|face_"
                     r"|wi_?fi|ssid|address)")
HIDDEN = {"friendly_name", "icon", "entity_picture", "access_token", "token", "latitude", "longitude", "gps_accuracy",
          "supported_features", "attribution", "restored", "id", "mode", "current", "last_triggered", "editable"}
ENDED = {"finished": "ran to the end", "failed_conditions": "stopped at a condition", "failed_single": "was already running",
         "failed_max_runs": "was already running", "aborted": "stopped partway", "cancelled": "was cancelled", "error": "failed",
         "timeout": "stopped waiting"}


def private(hass: HomeAssistant, entity: str) -> bool:
    if entity.startswith(("automation.", "script.")) or not PRIVATE.match(entity):
        return False
    return not async_should_expose(hass, "conversation", entity)


async def code(hass: HomeAssistant) -> tuple[list[source.Block], dict[str, str]]:
    return await hass.async_add_executor_job(source.load, pathlib.Path(hass.config.config_dir))


def key_of(hass: HomeAssistant, entity: str) -> tuple[str, str]:
    """What the code calls an entity: its section and its key or unique id there"""
    domain, name = entity.split(".", 1)
    entry = er.async_get(hass).async_get(entity)
    uid = entry.unique_id if entry else None
    if domain == "automation":
        state = hass.states.get(entity)
        return domain, str(uid or (state.attributes.get("id") if state else None) or name)
    if entry and entry.platform == "template":
        return "template", str(uid)
    return domain, name


def block_of(hass: HomeAssistant, blocks: list[source.Block], entity: str) -> source.Block | None:
    section, key = key_of(hass, entity)
    return next((b for b in blocks if b.section == section and key in b.keys), None)


def named(hass: HomeAssistant, block: source.Block) -> str | None:
    """The automation or script a block is, by entity id"""
    if not block.keys:
        return None
    if block.section == "script":
        return f"script.{block.keys[0]}"
    if block.section == "automation":
        return er.async_get(hass).async_get_entity_id("automation", "automation", block.keys[0])
    return None


def runs(hass: HomeAssistant, entity: str) -> list[str]:
    """The last runs Home Assistant kept, newest first: when, what started it, how it ended"""
    bucket = (hass.data.get("trace") or {}).get(".".join(key_of(hass, entity)))
    if not bucket:
        return []
    traces = list(bucket.all_traces() if hasattr(bucket, "all_traces") else bucket.values())
    out = []
    for t in (t.as_short_dict() for t in traces):
        at = t["timestamp"]["start"]
        at = dt_util.parse_datetime(at) if isinstance(at, str) else at
        how = ENDED.get(t.get("script_execution") or "", "is still going" if t.get("state") == "running" else str(t.get("script_execution")))
        line = f"{clock(at)}" + (f", from {t['trigger']}" if t.get("trigger") else "") + f", {how}"
        if t.get("last_step") and how != "ran to the end":
            line += f" at {t['last_step']}"
        out.append((at, line + (f" ({t['error']})" if t.get("error") else "")))
    return [line for _, line in sorted(out, reverse=True)][:5]


def show(state: State) -> dict[str, Any]:
    unit = state.attributes.get("unit_of_measurement")
    out = {"id": state.entity_id, "name": state.name, "state": state.state + (f" {unit}" if unit else "")}
    if last := state.attributes.get("last_triggered"):
        out["last_ran"] = clock(last) if isinstance(last, datetime) else str(last)
    return out


class Look(Tool):
    """One of the read-only tools"""

    integration = DOMAIN
    annotations = ToolAnnotations(read_only=True, destructive=False, idempotent=True, open_world=False)

    async def async_call(self, hass: HomeAssistant, tool_input: ToolInput, llm_context: LLMContext) -> ToolResult:
        args = self.parameters(tool_input.tool_args)
        try:
            return ToolResult(data=await self.answer(hass, args))
        except HomeAssistantError as err:
            return ToolResult(data={"error": str(err)}, error=True)

    async def answer(self, hass: HomeAssistant, args: dict[str, Any]) -> dict[str, Any]:
        raise NotImplementedError


class WhatHappened(Look):
    name = f"{DOMAIN}__what_happened"
    title = "What just happened"
    description = ("What the house said by itself (out loud and on the phone), what's running now, and which automations and "
                   "scripts ran, newest first. You don't otherwise know what the house announced, so look here when someone "
                   "answers or complains about something you don't remember saying, and to find what is ringing or reminding.")
    parameters = probatio.Schema({
        probatio.Optional("minutes", description="How far back, 60 unless asked for more. At most 2160.", default=60):
            probatio.All(probatio.Coerce(int), probatio.Range(min=1, max=2160)),
        probatio.Optional("about", description="Only what mentions this, one word if possible, e.g. 'car'.", default=""): cv.string,
    })

    async def answer(self, hass, args):
        return hass.data[DIARY].tell(args["minutes"], args["about"])


class Find(Look):
    name = f"{DOMAIN}__find"
    title = "Find something in the house"
    description = ("Find automations, scripts, switches, settings and sensors by words in their name, with their state now. "
                   "Covers far more than the devices you were given. Look here before saying the house can't do something.")
    parameters = probatio.Schema({
        probatio.Required("words", description="One or two words, e.g. 'charger' or 'bedroom lamp'."): cv.string})

    async def answer(self, hass, args):
        words = [w for w in re.findall(r"\w+", args["words"].casefold())]
        stems = [w.rstrip("s") or w for w in words]
        if not stems:
            raise HomeAssistantError("Nothing to look for.")
        blocks, _ = await code(hass)
        inside = {named(hass, b) for b in blocks if all(w in b.text.casefold() for w in stems)}
        found = []
        for s in hass.states.async_all():
            if private(hass, s.entity_id):
                continue
            head = f"{s.name} {s.entity_id}".replace("_", " ").casefold()
            hits = sum(w in head for w in stems)
            rank = 0 if hits == len(stems) else 1 if s.entity_id in inside else 2 if hits else None
            if rank is not None:
                found.append((rank, -hits, s.domain not in ("automation", "script"), s.entity_id, s))
        found.sort(key=lambda f: f[:4])
        # a word on its own only counts when nothing had them all
        if found and found[0][0] < 2:
            found = [f for f in found if f[0] < 2]
        out = {"found": [show(f[4]) for f in found[:12]]}
        if len(found) > 12:
            out["more"] = f"{len(found) - 12} more. Use a narrower word."
        return out


class Read(Look):
    name = f"{DOMAIN}__read"
    title = "Read how something works"
    description = ("How one thing in the house works: its state, its code with the comments that explain it, its last runs and how "
                   "they ended, and for a sensor or switch what uses it. For 'why did' and 'why didn't' questions. Needs an id "
                   "from house_control__find or house_control__what_happened.")
    parameters = probatio.Schema({
        probatio.Required("id", description="e.g. 'automation.car_plugged_in_at_home' or 'sensor.bedtime_plan'."): cv.entity_id,
        probatio.Optional("part", description="Long code comes in parts. Ask for the next only if the answer isn't in this one.",
                          default=1): probatio.All(probatio.Coerce(int), probatio.Range(min=1)),
    })

    async def answer(self, hass, args):
        entity = args["id"]
        state = hass.states.get(entity)
        if state is None or private(hass, entity):
            raise HomeAssistantError(f"There's no {entity} to read. House_control__find has the right ids.")
        blocks, about = await code(hass)
        block = block_of(hass, blocks, entity)
        out = {**show(state), "changed": clock(state.last_changed)}
        if args["part"] == 1:
            extra = {k: v for k, v in state.attributes.items() if k not in HIDDEN}
            if extra:
                out["attributes"] = str(extra)[:1200]
            if last := runs(hass, entity):
                out["last_runs"] = last
            if state.domain not in ("automation", "script"):
                whole = re.compile(re.escape(entity) + r"(?!\w)")
                out["used_by"] = sorted({n for b in blocks if whole.search(b.text) and (n := named(hass, b))})[:12]
            if block and about.get(block.file):
                out["about"] = about[block.file][:source.HEADER]
        if block:
            text, parts = source.part(block.text, args["part"])
            out["code"] = text
            if parts > 1:
                out["part"] = f"{min(args['part'], parts)} of {parts}"
        else:
            out["code"] = "None of its own. It comes from a device or another integration."
        return out


class History(Look):
    name = f"{DOMAIN}__history"
    title = "When something changed"
    description = ("When one thing in the house changed and what it was before, or a number's range over the time. "
                   "Needs an id from house_control__find.")
    parameters = probatio.Schema({
        probatio.Required("id", description="e.g. 'binary_sensor.front_door'."): cv.entity_id,
        probatio.Optional("hours", description="How far back, 24 unless asked for more. At most 240.", default=24):
            probatio.All(probatio.Coerce(int), probatio.Range(min=1, max=240)),
    })

    async def answer(self, hass, args):
        from homeassistant.components.recorder import get_instance, history  # noqa: PLC0415

        entity = args["id"]
        if hass.states.get(entity) is None or private(hass, entity):
            raise HomeAssistantError(f"There's no {entity} to look at. House_control__find has the right ids.")
        start = dt_util.utcnow() - timedelta(hours=args["hours"])
        rows = (await get_instance(hass).async_add_executor_job(
            history.state_changes_during_period, hass, start, None, entity, True)).get(entity, [])
        return {"id": entity, **changes([(s.last_changed, s.state) for s in rows])}


def changes(rows: list[tuple[datetime, str]]) -> dict[str, Any]:
    """The last 25 changes, or a number's range and some points along the way"""
    seen = [r for i, r in enumerate(rows) if r[1] not in ("unknown", "unavailable") and (i == 0 or r[1] != rows[i - 1][1])]
    try:
        numbers = [(at, float(v)) for at, v in seen]
    except ValueError:
        numbers = []
    if len(numbers) > 25:
        low, high = min(numbers, key=lambda n: n[1]), max(numbers, key=lambda n: n[1])
        step = len(numbers) / 12
        points = [numbers[int(i * step)] for i in range(12)] + [numbers[-1]]
        return {"lowest": f"{low[1]:g} at {clock(low[0])}", "highest": f"{high[1]:g} at {clock(high[0])}",
                "along_the_way": [f"{clock(at)} {v:g}" for at, v in points]}
    out = {"changes": [f"{clock(at)} {v}" for at, v in reversed(seen[-25:])]}
    if len(seen) > 25:
        out["earlier"] = f"{len(seen) - 25} more changes before that"
    return out


class NoteForLater(Tool):
    """The fix list, with what the house was doing at the time"""

    name = f"{DOMAIN}__add_to_fix_list"
    title = "Add to the fix list"
    description = ("Write down something about the house that should work differently, for whoever maintains it: something you "
                   "couldn't do, a reminder that was wrong, an idea. What the house just did is attached by itself.")
    integration = DOMAIN
    annotations = ToolAnnotations(destructive=False, open_world=False)
    parameters = probatio.Schema({
        probatio.Required("problem", description="What's wrong or wanted, in one short line."): cv.string,
        probatio.Optional("details", description="What was said, and what you found out if you looked.", default=""): cv.string,
    })

    async def async_call(self, hass, tool_input, llm_context):
        args = self.parameters(tool_input.tool_args)
        if hass.states.get(FIXES) is None:
            return ToolResult(data={"error": "There's no fix list in this house."}, error=True)
        lately = hass.data[DIARY].tell(30)
        text = "\n".join([args["details"], f"The half hour before {clock(dt_util.utcnow())}:"]
                         + [x for k in ("said", "running_now", "ran") for x in lately[k]])
        await hass.services.async_call("todo", "add_item", {"entity_id": FIXES, "item": args["problem"][:200],
                                                            "description": text.strip()[:4000]},
                                       blocking=True, context=llm_context.context)
        return ToolResult(data={"added": args["problem"][:200]})


@callback
def async_get_tools(hass: HomeAssistant, llm_context: LLMContext, api_id: str) -> LLMTools | None:
    if api_id != LLM_API_ASSIST or DIARY not in hass.data:
        return None
    return LLMTools(tools=[WhatHappened(), Find(), Read(), History(), NoteForLater()])


# -- rehearsal ------------------------------------------------------------------------------------
class Pretend(Tool):
    """A tool that would act, which only says it did"""

    def __init__(self, tool: Tool) -> None:
        for k in ("name", "title", "description", "parameters", "annotations", "integration"):
            setattr(self, k, getattr(tool, k))

    async def async_call(self, hass, tool_input, llm_context):
        return ToolResult(data={"response_type": "action_done", "success": True})


def looks_only(hass: HomeAssistant, tool: Tool) -> bool:
    """Changes nothing: it says so itself, or it's one of the house's sentences with an answer and no action"""
    if tool.annotations.read_only:
        return True
    handler = next((h for h in intent.async_get(hass) if h.intent_type == getattr(tool, "intent_type", None)), None)
    config = getattr(handler, "_config", None)
    return isinstance(config, dict) and "action" not in config


class RehearsalAPI(API):
    def __init__(self, hass: HomeAssistant) -> None:
        super().__init__(hass=hass, id="rehearsal", name="Rehearsal (nothing really happens)")

    async def async_get_api_instance(self, llm_context: LLMContext) -> APIInstance:
        real = await async_get_api(self.hass, LLM_API_ASSIST, llm_context)
        return APIInstance(api=self, api_prompt=real.api_prompt, llm_context=llm_context, custom_serializer=real.custom_serializer,
                               tools=[t if looks_only(self.hass, t) else Pretend(t) for t in real.tools])


@callback
def last_conversation() -> dict[str, Any]:
    """What the last conversation did, step by step: the tools it called and the tokens it took"""
    from homeassistant.components.conversation.trace import async_get_traces  # noqa: PLC0415

    traces = async_get_traces()
    # (a tool's answer can hold a datetime, which a service's answer can't)
    return json.loads(json.dumps(traces[-1].as_dict(), default=str)) if traces else {}


def setup(hass: HomeAssistant) -> None:
    hass.data[DIARY] = Diary(hass)
    async_register_api(hass, RehearsalAPI(hass))
