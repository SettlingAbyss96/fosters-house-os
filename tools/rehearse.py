#!/usr/bin/env python3
"""Ask Jarvis things without the house doing any of them, to try a prompt, a model or a setting.

  python tools/rehearse.py QUESTIONS [key=value ...] [--out FILE] [--repeat N]

QUESTIONS is a text file with one question a line, # for comments. A line starting with + carries on
the conversation above it. key=value changes one of the agent's own settings for the rehearsal
(chat_model, effort, tool_search), and everything else is copied from the real one.

It adds a second agent with this checkout's prompt and the rehearsal tools
(custom_components/house_control/lookup.py): looking things up really looks, and anything that would act
only says it did. The agent is gone again at the end, whatever happens. The questions do go to the
provider, so a run costs what that many real ones would. For each it prints how long it took, the
tokens, the tools it called and what it would have said, and --out keeps the lot as JSON."""
import json
import pathlib
import statistics
import sys
import time

import setup_ha as deploy
from ha import WS, rest

NAME = "Jarvis rehearsal"
line_in = WS()


def ask(command):
    try:
        return line_in.call(command)
    except SystemExit as e:
        sys.exit(f"{command['type']}: {e}")


def fields(form, given):
    """A form filled with what it suggests, and ours on top"""
    out = {}
    for f in form.get("data_schema") or []:
        value = given.get(f["name"], (f.get("description") or {}).get("suggested_value", f.get("default")))
        if value is not None:
            out[f["name"]] = value
    return out


def settings(entry, sub):
    """The real agent's settings, read off its own form, which is then closed without saving"""
    form = rest("POST", "/api/config/config_entries/subentries/flow", {"handler": [entry, "conversation"], "subentry_id": sub})
    out = {}
    while form.get("type") == "form":
        now = fields(form, {})
        out.update(now)
        if form.get("last_step") or form["step_id"] == "model":
            break
        form = rest("POST", f"/api/config/config_entries/subentries/flow/{form['flow_id']}", now)
    if form.get("type") == "form":
        rest("DELETE", f"/api/config/config_entries/subentries/flow/{form['flow_id']}")
    return out


def add(entry, given):
    form = rest("POST", "/api/config/config_entries/subentries/flow", {"handler": [entry, "conversation"]})
    for _ in range(5):
        if form.get("type") != "form":
            break
        form = rest("POST", f"/api/config/config_entries/subentries/flow/{form['flow_id']}", fields(form, given))
        if form.get("errors"):
            sys.exit(f"the rehearsal agent wasn't accepted: {form['errors']}")
    if form.get("type") != "create_entry":
        sys.exit(f"the rehearsal agent wasn't made: {form}")


def rehearsal(entry):
    return [s for s in ask({"type": "config_entries/subentries/list", "entry_id": entry}) if s["title"] == NAME]


def step(text, agent, device, conversation):
    t = time.monotonic()
    r = ask({"type": "conversation/process", "text": text, "agent_id": agent, "device_id": device, "conversation_id": conversation})
    took = time.monotonic() - t
    done = rest("POST", "/api/services/house_control/rehearsed?return_response", {})["service_response"]
    tools, tokens = [], {}
    for e in done.get("events", []):
        data = e.get("data") or {}
        if e["event_type"] == "tool_call":
            tools.append([data.get("tool_name"), data.get("tool_args")])
        for k, v in (data.get("stats") or {}).items():
            if isinstance(v, (int, float)):
                tokens[k] = tokens.get(k, 0) + v
    said = r["response"]["speech"].get("plain", {}).get("speech", "")
    return {"heard": text, "said": said, "seconds": round(took, 1), "tools": tools, "tokens": tokens}, r["conversation_id"]


def main():
    args = sys.argv[1:]
    if not args or args[0].startswith("-"):
        sys.exit(__doc__)
    take = lambda flag: args.pop(args.index(flag) + 1) if flag in args else None  # noqa: E731
    out, repeat = take("--out"), int(take("--repeat") or 1)
    given = dict(a.split("=", 1) for a in args[1:] if "=" in a)
    given = {k: int(v) if v.isdigit() else {"true": True, "false": False}.get(v, v) for k, v in given.items()}
    lines = [q.strip() for q in pathlib.Path(args[0]).read_text(encoding="utf-8").splitlines()]
    lines = [q for q in lines if q and not q.startswith("#")] * repeat

    reg = {e["entity_id"]: e for e in ask({"type": "config/entity_registry/list"})}
    real = reg["conversation.jarvis_cloud"]
    device = reg.get("assist_satellite.hub_500_voice_assist_satellite", {}).get("device_id")
    entry, results = real["config_entry_id"], []
    given = {**settings(entry, real["config_subentry_id"]), "prompt": deploy.prompt(), **given,
             "llm_hass_api": ["rehearsal"], "name": NAME}
    print(", ".join(f"{k} {given[k]}" for k in ("chat_model", "effort", "max_tokens") if k in given))
    try:
        add(entry, given)
        for _ in range(30):
            subs = {s["subentry_id"] for s in rehearsal(entry)}
            agent = next((e["entity_id"] for e in ask({"type": "config/entity_registry/list"})
                          if e.get("config_subentry_id") in subs and e["entity_id"].startswith("conversation.")), None)
            if agent and rest("GET", f"/api/states/{agent}", strict=False):
                break
            time.sleep(1)
        conversation = None
        for line in lines:
            more = line.startswith("+")
            r, conversation = step(line.lstrip("+ "), agent, device, conversation if more else None)
            results.append(r)
            print(f"\n{'  + ' if more else ''}{r['heard']}\n  {r['seconds']} s, {r['tokens']}")
            for name, a in r["tools"]:
                print(f"  > {name} {json.dumps(a, ensure_ascii=False)}")
            print(f"  = {r['said']}")
    finally:
        for s in rehearsal(entry):
            ask({"type": "config_entries/subentries/delete", "entry_id": entry, "subentry_id": s["subentry_id"]})
        if out:
            pathlib.Path(out).write_text(json.dumps({"settings": {k: v for k, v in given.items() if k != "prompt"}, "results": results},
                                                    indent=1, ensure_ascii=False), encoding="utf-8")
    if results:
        print(f"\n{len(results)} questions, {statistics.median(r['seconds'] for r in results)} s in the middle")


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    main()
