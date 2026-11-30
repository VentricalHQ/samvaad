"""Run a training command at the lowest priority and keep it out of the way of live calls (TECH-91).

Every `poll_s` seconds it reads GET /api/health: while `active_call` is set the training process group is PAUSED (SIGSTOP) and when the call ends it is resumed (SIGCONT),
so a call never competes with it for the Mac. If the health page cannot be read the process is paused too (a call might be running). stdlib only.

    python src/voice_agent/reply_writer/ft_supervise.py --health http://localhost:9305/api/health -- <command...>"""
import argparse
import json
import os
import signal
import subprocess
import sys
import time
import urllib.request


def call_active(url: str, timeout: float = 3.0) -> bool | None:
    """True when a call is in progress, False when idle, None when the page cannot be read."""
    try:
        with urllib.request.urlopen(url, timeout=timeout) as r:
            return json.load(r).get("active_call") is not None
    except Exception:
        return None


def supervise(cmd: list[str], health: str, poll_s: float = 60.0, active=call_active, nice: bool = True, log=print, sleep=time.sleep) -> int:
    proc = subprocess.Popen(["nice", "-n", "19", *cmd] if nice else cmd, start_new_session=True)  # its own process group: the whole tree is stopped and continued together
    paused = False
    log(f"started pid {proc.pid}")
    try:
        while proc.poll() is None:
            state = active(health)
            should_pause = state is not False  # a call, or no answer: stay out of the way
            if should_pause and not paused:
                os.killpg(proc.pid, signal.SIGSTOP)
                paused = True
                log("paused: " + ("a call is active" if state else "health unreadable"))
            elif not should_pause and paused:
                os.killpg(proc.pid, signal.SIGCONT)
                paused = False
                log("resumed")
            sleep(poll_s if not paused else min(poll_s, 15))  # (a paused run looks again sooner)
    except BaseException:
        try:
            os.killpg(proc.pid, signal.SIGCONT)
            os.killpg(proc.pid, signal.SIGTERM)
        except ProcessLookupError:
            pass
        raise
    return proc.returncode


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--health", default="http://localhost:9305/api/health")
    ap.add_argument("--poll", type=float, default=60.0)
    ap.add_argument("cmd", nargs=argparse.REMAINDER)
    args = ap.parse_args()
    cmd = args.cmd[1:] if args.cmd and args.cmd[0] == "--" else args.cmd
    return supervise(cmd, args.health, args.poll)


if __name__ == "__main__":
    sys.exit(main())
