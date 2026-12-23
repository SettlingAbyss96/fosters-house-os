"""What the house said and what ran, for the last day and a half, so Jarvis can answer for it. An
announcement never goes through the agent, and one that doesn't know the house just spoke takes "I
already did that" for the TV. Kept in memory. The phone's side of it from before a restart comes back
from sensor.house_log (packages/house_log.yaml)."""

from __future__ import annotations

from collections import OrderedDict, deque
from datetime import datetime, timedelta
from typing import Any

from homeassistant.const import EVENT_CALL_SERVICE
from homeassistant.core import Event, HomeAssistant, callback
from homeassistant.util import dt as dt_util

KEEP = timedelta(hours=36)
SPOKEN = {("assist_satellite", "announce"): "out loud", ("assist_satellite", "start_conversation"): "out loud",
          ("script", "computer_say"): "on the computer", ("notify", "mobile_app_phone"): "on the phone"}
# they only pass a message on, so they're never who it came from
CARRIERS = {"script.tell_resident", "script.computer_say"}
# what the journal asks has the names of places in it, and those don't leave the house (docs/privacy.md)
JOURNAL = "script.journal_ask"


def clock(t: datetime) -> str:
    """A time the way it's said: 5:31 AM, yesterday 11:02 PM, Mon 7:15 AM"""
    t, now = dt_util.as_local(t), dt_util.now()
    days = (now.date() - t.date()).days
    day = "" if days == 0 else "yesterday " if days == 1 else t.strftime("%a ")
    return f"{day}{t.hour % 12 or 12}:{t:%M} {'AM' if t.hour < 12 else 'PM'}"


class Diary:
    def __init__(self, hass: HomeAssistant) -> None:
        self.hass = hass
        self.since = dt_util.utcnow()
        self.said: deque[dict] = deque(maxlen=300)
        self.ran: deque[dict] = deque(maxlen=3000)
        self.runs: OrderedDict[str, str] = OrderedDict()     # a run's context: who it was
        hass.bus.async_listen("automation_triggered", self.on_run)
        hass.bus.async_listen("script_started", self.on_run)
        hass.bus.async_listen(EVENT_CALL_SERVICE, self.on_call,
                              event_filter=callback(lambda d: (d["domain"], d["service"]) in SPOKEN))

    @callback
    def on_run(self, event: Event) -> None:
        entity = event.data.get("entity_id")
        if not entity:
            return
        if entity not in CARRIERS:
            self.runs[event.context.id] = entity
            while len(self.runs) > 500:
                self.runs.popitem(last=False)
        self.ran.append({"at": event.time_fired, "id": entity, "name": event.data.get("name", entity),
                         "from": event.data.get("source")})

    @callback
    def on_call(self, event: Event) -> None:
        data = event.data.get("service_data") or {}
        text = str(data.get("message") or data.get("start_message") or "").strip()
        if text and text != "clear_notification":
            by = self.runs.get(event.context.id)
            text = "Asked about the day, for the journal." if by == JOURNAL else text[:300]
            self.said.append({"at": event.time_fired, "text": text, "by": by,
                              "how": SPOKEN[event.data["domain"], event.data["service"]]})

    def _name(self, entity: str) -> str:
        state = self.hass.states.get(entity)
        return f"{state.name}, {entity}" if state else entity

    def running(self) -> list[str]:
        """Automations and scripts in the middle of something right now"""
        return [self._name(s.entity_id) for s in self.hass.states.async_all(("automation", "script"))
                if (s.attributes.get("current") or 0) > 0]

    def tell(self, minutes: int, about: str = "") -> dict[str, Any]:
        """The last so many minutes, newest first, as lines. With about, only what mentions it"""
        start = dt_util.utcnow() - min(timedelta(minutes=minutes), KEEP)
        words = [w.rstrip("s") for w in about.casefold().split()]
        # with guests over, what only went to the phone stays there
        guests = self.hass.states.is_state("input_boolean.guest_mode", "on")

        def fits(*texts: Any) -> bool:
            return not words or any(w in str(t).casefold() for t in texts if t for w in words)

        said: OrderedDict[tuple, dict] = OrderedDict()
        entries = list(self.said)
        log = self.hass.states.get("sensor.house_log")
        for e in (log.attributes.get("entries") if log else None) or []:
            at = dt_util.utc_from_timestamp(e.get("last") or e.get("at") or 0)
            if at < self.since and e.get("key") != "night":
                entries.append({"at": at, "text": str(e.get("what")), "by": None,
                                "how": "on the phone" if str(e.get("key")).startswith("phone:") else "noted"})
        for e in sorted(entries, key=lambda e: e["at"], reverse=True):
            if e["at"] >= start and fits(e["text"], e["by"]):
                hit = said.setdefault((e["text"], e["by"]), {**e, "n": 0, "how": []})
                hit["n"] += 1
                if e["how"] not in hit["how"]:
                    hit["how"].append(e["how"])

        ran: OrderedDict[str, dict] = OrderedDict()
        for r in reversed(self.ran):
            if r["at"] >= start and fits(r["name"], r["id"]):
                ran.setdefault(r["id"], {**r, "n": 0})["n"] += 1
        # the ones on a clock would crowd out everything else
        busy = max(6, minutes / 10)
        said = {k: e for k, e in said.items() if not (guests and e["how"] == ["on the phone"])}
        lines = {
            "said": [f"{clock(e['at'])} {' and '.join(e['how'])}{' x' + str(e['n']) if e['n'] > len(e['how']) else ''}: {e['text']}"
                     + (f" ({self._name(e['by'])})" if e["by"] else "") for e in list(said.values())[:12]],
            "running_now": [x for x in self.running() if fits(x)][:10],
            "ran": [f"{clock(r['at'])} {r['name']} ({r['id']})" + (f" x{r['n']}" if r["n"] > 1 else "")
                    + (f", from {r['from']}" if r["from"] else "")
                    for r in ran.values() if words or r["n"] <= busy][:20],
        }
        if start < self.since:
            lines["note"] = f"Home Assistant restarted at {clock(self.since)}. From before it only phone messages are kept."
        return lines
