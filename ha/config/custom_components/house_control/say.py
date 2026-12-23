"""Saying something out loud, one at a time. Home Assistant refuses an announcement while another is still
going, with an error that has no words in it, and what was refused is never said. A car reminder ate my good
morning that way once, and then the house told my phone the alarm was broken."""

from __future__ import annotations

import asyncio

from homeassistant.core import Context, Event, HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.event import async_track_state_change_event

SATELLITE = "assist_satellite.hub_500_voice_assist_satellite"
FREE = ("idle", "unavailable", "unknown")
# seconds, about as long as the longest briefing takes. After that it's tried anyway. The alarms ask for less
PATIENCE = 60


class Speaker:
    def __init__(self, hass: HomeAssistant) -> None:
        self.hass = hass
        self.turn = asyncio.Lock()

    async def _free(self) -> None:
        """Until the satellite isn't listening, thinking or talking"""
        done = asyncio.Event()

        @callback
        def look(_event: Event | None = None) -> None:
            state = self.hass.states.get(SATELLITE)
            if state is None or state.state in FREE:
                done.set()

        stop = async_track_state_change_event(self.hass, SATELLITE, look)
        try:
            look()
            await done.wait()
        finally:
            stop()

    async def _wait(self, seconds: float) -> bool:
        """This one's turn, or False when it took too long"""
        try:
            async with asyncio.timeout(seconds):
                await self.turn.acquire()
                try:
                    await self._free()
                except BaseException:
                    self.turn.release()
                    raise
        except TimeoutError:
            return False
        return True

    async def say(self, message: str, preannounce: bool, wait: float, context: Context) -> None:
        mine = await self._wait(wait)
        try:
            await self.hass.services.async_call(
                "assist_satellite", "announce", {"entity_id": SATELLITE, "message": message, "preannounce": preannounce},
                blocking=True, context=context)
        except HomeAssistantError as err:
            raise HomeAssistantError(f"Couldn't say it: {str(err) or 'the speaker was busy'}") from err
        finally:
            if mine:
                self.turn.release()
