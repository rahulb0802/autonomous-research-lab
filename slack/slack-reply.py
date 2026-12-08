#!/usr/bin/env python3
"""slack-reply <comp> <thread_ts> "<text>" : post an orchestrator's answer into Rahul's Slack thread.
Max 1,500 characters (keep details in the session); max 20 replies per competition per hour."""
import datetime as dt, json, sys, time, urllib.request
from pathlib import Path

CONF = Path.home() / ".config" / "comps-notify"
LOG = Path.home() / "comps" / "notify.log"
RATE = CONF / "reply_rate.json"
COMPS = {"quantum", "santa", "bdb", "squares"}


def main():
    if len(sys.argv) < 4:
        sys.exit('usage: slack-reply <comp> <thread_ts> "<short answer>"')
    comp, ts, text = sys.argv[1], sys.argv[2], " ".join(sys.argv[3:]).strip()
    if comp not in COMPS:
        sys.exit(f"unknown competition {comp}")
    threads = json.loads((CONF / "threads.json").read_text()) if (CONF / "threads.json").exists() else {}
    t = threads.get(ts)
    if not t:
        sys.exit("unknown thread id: only reply to threads Rahul started via Slack")
    now = time.time()
    try:
        rate = json.loads(RATE.read_text())
    except Exception:
        rate = {}
    recent = [x for x in rate.get(comp, []) if now - x < 3600]
    if len(recent) >= 20:
        sys.exit("reply rate limit reached (20/hour); put it in your session instead")
    if len(text) > 1500:
        text = text[:1499].rstrip() + "…"
    token = (CONF / "slack_bot_token").read_text().strip()
    body = json.dumps({"channel": t["channel"], "thread_ts": ts, "text": f"*{comp}*: {text}"}).encode()
    req = urllib.request.Request("https://slack.com/api/chat.postMessage", data=body, headers={
        "Content-Type": "application/json; charset=utf-8", "Authorization": f"Bearer {token}"})
    resp = json.loads(urllib.request.urlopen(req, timeout=20).read())
    if not resp.get("ok"):
        sys.exit(f"Slack error: {resp.get('error')}")
    rate[comp] = recent + [now]
    RATE.write_text(json.dumps(rate))
    with open(LOG, "a") as f:
        f.write(f"{dt.datetime.now(dt.timezone.utc):%FT%TZ} slack-reply from {comp} thread {ts}: {text[:200]}\n")
    print("posted")


if __name__ == "__main__":
    main()
