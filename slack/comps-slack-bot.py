#!/usr/bin/env python3
"""Slack <-> orchestrators bridge for Rahul's #comps channel (Socket Mode; no inbound ports).

In Slack (only messages from Rahul's own Slack user are acted on):
  quantum: <question or instruction>     (also @quantum, santa:, bdb:, squares:)
  all: <message>                         broadcast to all four orchestrators
  status                                 Claude-written status of all four (doesn't interrupt agents)
  help                                   usage
Plain replies inside a thread that was routed to a competition go to that same competition.

Orchestrators answer with:  slack-reply <comp> <thread_ts> "<short answer>"
Secrets: ~/.config/comps-notify/{slack_bot_token,slack_app_token,owner_id}. Log: ~/comps/notify.log
"""
import datetime as dt, json, os, re, subprocess, threading
from pathlib import Path

from slack_bolt import App
from slack_bolt.adapter.socket_mode import SocketModeHandler

HOME = Path.home()
CONF = HOME / ".config" / "comps-notify"
THREADS = CONF / "threads.json"
LOG = HOME / "comps" / "notify.log"
COMPS = ["quantum", "santa", "bdb", "squares"]
OWNER = (CONF / "owner_id").read_text().strip()
app = App(token=(CONF / "slack_bot_token").read_text().strip())
lock = threading.Lock()
ROUTE = re.compile(r"^\s*@?(quantum|santa|bdb|squares|all|status|help)\b[\s:,\-]*(.*)$", re.I | re.S)
HELP = ("*How to talk to the agents here*\n"
        "• `quantum: <question or instruction>` (also `santa:`, `bdb:`, `squares:`, or `@quantum ...`)\n"
        "• `all: <message>` sends to all four\n"
        "• `status`: quick status of all four (doesn't interrupt them)\n"
        "• Reply inside a thread to keep talking to the same competition.\n"
        "Answers come back in the thread; details stay in the agent's session (Claude app).")


def log(msg):
    with open(LOG, "a") as f:
        f.write(f"{dt.datetime.now(dt.timezone.utc):%FT%TZ} slack-bot: {msg}\n")


def load_threads():
    try:
        return json.loads(THREADS.read_text())
    except Exception:
        return {}


def remember(ts, comp, channel):
    with lock:
        t = load_threads()
        t[ts] = {"comp": comp, "channel": channel, "at": dt.datetime.now(dt.timezone.utc).isoformat()}
        THREADS.write_text(json.dumps(t))


def deliver(comp, thread_ts, text):
    msg = (f"[Slack from Rahul; answer in Slack with: slack-reply {comp} {thread_ts} \"<short answer>\"; "
           f"keep details in your session] {text}")
    r = subprocess.run([str(HOME / "bin" / "tell-agent"), comp, msg], capture_output=True, text=True, timeout=120)
    ok = r.returncode == 0
    log(f"to {comp} thread {thread_ts}: {'delivered' if ok else 'FAILED'}: {text[:200]}")
    return ok


def react(client, channel, ts, name):
    try:
        client.reactions_add(channel=channel, timestamp=ts, name=name)
    except Exception:
        pass


@app.event("message")
def on_message(event, client, say):
    if event.get("user") != OWNER or event.get("subtype") or event.get("bot_id"):
        return
    channel, ts, text = event["channel"], event["ts"], (event.get("text") or "").strip()
    thread_ts = event.get("thread_ts")
    m = ROUTE.match(text)
    if m:
        target, body = m.group(1).lower(), m.group(2).strip()
    elif thread_ts and load_threads().get(thread_ts):
        target, body = load_threads()[thread_ts]["comp"], text
    else:
        return  # ordinary chatter in the channel
    root = thread_ts or ts
    if target == "help":
        say(text=HELP, thread_ts=root)
        return
    if target == "status":
        react(client, channel, ts, "eyes")
        def run():
            r = subprocess.run([str(HOME / "bin" / "comps-digest-ai"), "--dry-run"],
                               capture_output=True, text=True, timeout=400)
            out = (r.stdout or "").strip() or "Couldn't build the status right now; try again in a minute."
            client.chat_postMessage(channel=channel, thread_ts=root, text=out)
            log("status posted")
        threading.Thread(target=run, daemon=True).start()
        return
    if not body:
        say(text=f"What should I tell {target}? Write `{target}: <message>`.", thread_ts=root)
        return
    targets = COMPS if target == "all" else [target]
    for c in targets:
        remember(root, c if target != "all" else "all", channel)
    failed = []
    for c in targets:
        if not deliver(c, root, body):
            failed.append(c)
    react(client, channel, ts, "warning" if failed else "eyes")
    if failed:
        say(text=f"Couldn't deliver to: {', '.join(failed)} (session busy or not running). Try again shortly.",
            thread_ts=root)


if __name__ == "__main__":
    log("starting")
    SocketModeHandler(app, (CONF / "slack_app_token").read_text().strip()).start()
