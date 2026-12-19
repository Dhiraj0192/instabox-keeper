#!/usr/bin/env python3
"""Instabox free-plan keeper, GitHub Actions edition.

Runs on GitHub's runner on a schedule, so it keeps the sandbox awake even
when the owner's laptop is off.

  - Each tick runs `exec true` in the machine. That counts as "use": the
    30-minute idle pause never fires and the run limit grows
    120 -> 240 -> 360 -> 480 minutes.
  - Before the 480-minute ceiling (at 420 min) it pauses then resumes the
    machine. That ends the run with no cooldown owed and starts a fresh
    120-minute run, so the free-plan cooldown ladder never starts.
  - A machine paused or stopped by hand is left alone.
"""

import json
import os
import sys
import time
import uuid
import urllib.error
import urllib.request
from datetime import datetime, timezone

MACHINE = os.environ.get("INSTABOX_MACHINE", "m_agriuh252cwgwmbfttw76x3k3y")
BASE = "https://api.instabox.sh"
RESET_AFTER_MIN = int(os.environ.get("INSTABOX_KEEPER_RESET_AFTER_MIN", "420"))


def log(msg: str) -> None:
    now = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    print(f"{now} {msg}", flush=True)


def api(method: str, path: str, body=None, idem: bool = False):
    key = os.environ.get("INSTABOX_API_KEY", "").strip()
    if not key:
        log("INSTABOX_API_KEY is missing")
        sys.exit(1)
    headers = {"X-API-Key": key, "Accept": "application/json"}
    data = None
    if body is not None:
        data = json.dumps(body).encode()
        headers["Content-Type"] = "application/json"
    if idem:
        headers["Idempotency-Key"] = str(uuid.uuid4())
    req = urllib.request.Request(BASE + path, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=90) as r:
            raw = r.read()
            return r.status, (json.loads(raw) if raw else {})
    except urllib.error.HTTPError as e:
        raw = e.read()
        try:
            return e.code, json.loads(raw) if raw else {}
        except ValueError:
            return e.code, {"raw": raw[:200].decode("utf-8", "replace")}
    except Exception as e:  # network, DNS, timeout
        return 0, {"error": {"code": "network", "message": str(e)}}


def parse_ts(s: str) -> float:
    return datetime.fromisoformat(s.replace("Z", "+00:00")).timestamp()


def main() -> int:
    status, m = api("GET", f"/v1/machines/{MACHINE}")
    if status != 200:
        log(f"GET failed status={status} body={json.dumps(m)[:200]}")
        return 1

    state = m.get("state")
    now = time.time()
    cooldown_until = m.get("cooldownUntil")

    if cooldown_until and parse_ts(cooldown_until) > now:
        left = int(parse_ts(cooldown_until) - now)
        log(f"cooldown until {cooldown_until} ({left}s left); waiting")
        return 0

    # A machine paused or stopped by hand stays offline until the owner resumes it.
    if state in ("suspended", "paused", "stopped") and not m.get("autoSuspendedAt"):
        log(f"state={state} was set by hand; leaving it alone")
        return 0

    run_started = m.get("runStartedAt")
    elapsed_min = (now - parse_ts(run_started)) / 60 if run_started else 0.0

    if state == "running" and elapsed_min >= RESET_AFTER_MIN:
        s1, b1 = api("POST", f"/v1/machines/{MACHINE}/suspend", {}, idem=True)
        log(f"reset: pause status={s1} elapsed={elapsed_min:.0f}m")
        if s1 not in (200, 202, 204):
            log(f"reset pause failed: {json.dumps(b1)[:200]}")
            return 1
        for _ in range(20):
            time.sleep(3)
            st, mm = api("GET", f"/v1/machines/{MACHINE}")
            if st == 200 and mm.get("state") == "suspended":
                break
        s2, b2 = api("POST", f"/v1/machines/{MACHINE}/resume", {}, idem=True)
        log(f"reset: resume status={s2} body={json.dumps(b2)[:160]}")
        return 0 if s2 in (200, 202, 204) else 1

    # Plain exec: wakes a machine that paused itself and counts as "use" while running.
    s, b = api("POST", f"/v1/machines/{MACHINE}/exec", {"cmd": "true", "timeoutSeconds": 20})
    if s == 200:
        log(f"keepalive ok state={state} elapsed={elapsed_min:.0f}m limit={m.get('maxRunMinutes')}")
        return 0
    code = (b.get("error") or {}).get("code", "")
    log(f"keepalive status={s} code={code} body={json.dumps(b)[:200]}")
    return 0 if s in (409, 429) or code in ("machine_not_running", "quota_exceeded") else 1


if __name__ == "__main__":
    sys.exit(main())
