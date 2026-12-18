#!/usr/bin/env python3
"""
breathe.py — small Flask app + background auto-pinger (multi-target, fixed path handling).

Behavior:
- GET  /                  -> status JSON (shows forward_to list)
- GET  /send_wave        -> send a single GET to TARGET_URL
- POST /receive_pulse    -> forward incoming JSON/form to FORWARD_URLS
- GET  /receive_pulse    -> same, for compatibility
- POST /pulse_receiver   -> receive a pulse from another service
- Background thread      -> optionally sends POST pulses to FORWARD_URLS
                            at random intervals between MIN_INTERVAL
                            and MAX_INTERVAL.

ENV vars:
- TARGET_URL       : where /send_wave will GET
                       (default: https://exercise-go9d.onrender.com)
- FORWARD_URL      : legacy single forward target (kept for compatibility)
- FORWARD_URLS     : comma-separated list of forward targets (preferred).
                      Can be full path or base. The code normalizes so
                      each entry ends with /pulse_receiver.
- FORWARD_TOKEN    : optional header value X-PULSE-TOKEN when forwarding
- AUTO_PING        : "true"/"1"/"yes" to enable background pinger
                      (default: true)
- MIN_INTERVAL     : minimum seconds for random interval (default: 15)
- MAX_INTERVAL     : maximum seconds for random interval (default: 49)
- PER_TARGET_DELAY : seconds to sleep between posting to targets
                      (default: 0.15)
- PORT             : port to listen on (default: 5001)
"""

import os
import time
import random
import threading
import sys

from flask import Flask, request, jsonify

# Defensive requests import — app runs without requests,
# but network operations fail gracefully.
try:
    import requests
except Exception:
    requests = None


# ------------------------
# Default targets
# ------------------------

DEFAULT_TARGET_BASE = "https://exercise-go9d.onrender.com"
DEFAULT_PULSE_PATH = "/pulse_receiver"

# IMPORTANT:
# Each target is a separate list item.
DEFAULT_FORWARD_URLS = [
    "https://exercise-go9d.onrender.com",
    "https://tomorrow-au2q.onrender.com",
    "https://tomorrow-personal-app.onrender.com",
    "https://breathe-5006.onrender.com",
    "https://church-i0im.onrender.com",
    "https://beacon-cloud.onrender.com",
    "https://tomorrowapp.onrender.com",
    "https://discovery-tx8d.onrender.com",
    "https://oedge.onrender.com",
    "https://e-agriculture.onrender.com",
    "https://davidsconnect.onrender.com",
    "https://breathe-xozy.onrender.com",
    "https://tomorrow-agsg.onrender.com",
    "https://luxhari.onrender.com/",
    "https://Jevics.onrender.com",
    "https://riverhomes.onrender.com",
    "https://prime-1-rd0g.onrender.com",
    "https://denmart.onrender.com",
    "https://house-hunter-ba7e.onrender.com",
    "https://trt-isfa.onrender.com",
    "https://schoolskenyastar.onrender.com",
    # FIXED: these are TWO separate targets, not one comma-joined string.
    "https://toror-technology.onrender.com",
    "https://otravel-bleg.onrender.com",
    "https://choices-6ej4.onrender.com",
    "https://travel.trorinovationstech.co.ke,"
]



# ------------------------
# Config (env-driven)
# ------------------------

TARGET_URL = os.environ.get(
    "TARGET_URL",
    DEFAULT_TARGET_BASE
).strip()

LEGACY_FORWARD = os.environ.get("FORWARD_URL", "").strip()
raw_list = os.environ.get("FORWARD_URLS", "").strip()

# Optional outgoing pulse token
FORWARD_TOKEN = os.environ.get("FORWARD_TOKEN")

AUTO_PING = os.environ.get(
    "AUTO_PING",
    "true"
).lower() in ("1", "true", "yes")


# Intervals
try:
    MIN_INTERVAL = float(
        os.environ.get("MIN_INTERVAL", "15")
    )
    MAX_INTERVAL = float(
        os.environ.get("MAX_INTERVAL", "49")
    )
except Exception:
    MIN_INTERVAL = 15.0
    MAX_INTERVAL = 49.0


try:
    PER_TARGET_DELAY = float(
        os.environ.get("PER_TARGET_DELAY", "0.15")
    )
except Exception:
    PER_TARGET_DELAY = 0.15


# Sanitize sane values
if (
    MIN_INTERVAL <= 0
    or MAX_INTERVAL <= 0
    or MIN_INTERVAL > MAX_INTERVAL
):
    MIN_INTERVAL = 15.0
    MAX_INTERVAL = 49.0

if PER_TARGET_DELAY < 0:
    PER_TARGET_DELAY = 0.0


# ------------------------
# Helper to normalize target URLs
# ------------------------

def normalize_target_candidate(candidate: str):
    """
    Accept candidate that may be:
    - a full URL ending with /pulse_receiver
    - a base like https://example.com

    Returns a definitive URL ending with exactly one
    /pulse_receiver.
    """
    if not candidate:
        return None

    c = candidate.strip()

    if not c:
        return None

    c = c.rstrip()

    # Remove any existing /pulse_receiver fragments
    # so we avoid duplication.
    lower = c.lower().rstrip("/")

    while lower.endswith(DEFAULT_PULSE_PATH):
        c = c[:-len(DEFAULT_PULSE_PATH)].rstrip("/")
        lower = c.lower().rstrip("/")

    return c.rstrip("/") + DEFAULT_PULSE_PATH


# ------------------------
# Build final FORWARD_URLS list
# ------------------------

FORWARD_URLS = []

# 1. Environment variable (preferred)
if raw_list:
    items = [
        item.strip()
        for item in raw_list.split(",")
        if item.strip()
    ]
    FORWARD_URLS.extend(items)

# 2. Legacy single forward
elif LEGACY_FORWARD:
    FORWARD_URLS.append(LEGACY_FORWARD)

# 3. Default all important targets
else:
    FORWARD_URLS.extend(DEFAULT_FORWARD_URLS)


# Normalize
FORWARD_URLS = [
    normalize_target_candidate(u)
    for u in FORWARD_URLS
    if u
]


# Remove duplicates while preserving order
seen = set()
final_targets = []

for u in FORWARD_URLS:
    if u not in seen:
        seen.add(u)
        final_targets.append(u)

FORWARD_URLS = final_targets


# ------------------------
# Flask app + session
# ------------------------

app = Flask(__name__)

_start_time = time.time()

session = requests.Session() if requests else None


def _log(*args, **kwargs):
    print(*args, **kwargs)
    sys.stdout.flush()


# Log final forward targets at startup
_log("breathe: forward targets:")

for target in FORWARD_URLS:
    _log("  -", target)


# ------------------------
# Routes
# ------------------------

@app.route("/")
def root():
    return jsonify({
        "status": "alive",
        "uptime_seconds": int(time.time() - _start_time),
        "auto_ping": AUTO_PING,
        "min_interval": MIN_INTERVAL,
        "max_interval": MAX_INTERVAL,
        "forward_to": FORWARD_URLS,
        "per_target_delay": PER_TARGET_DELAY,
    })


@app.route("/send_wave", methods=["GET"])
def send_wave():
    """Send a single GET to TARGET_URL."""
    if not session:
        return jsonify({
            "status": "error",
            "error": "requests not installed",
        }), 500

    try:
        response = session.get(
            TARGET_URL,
            timeout=10
        )

        return jsonify({
            "status": "ok",
            "target": TARGET_URL,
            "code": response.status_code,
        }), 200

    except Exception as exc:
        return jsonify({
            "status": "error",
            "error": str(exc),
        }), 500


@app.route("/receive_pulse", methods=["POST", "GET"])
def receive_pulse():
    """
    Accept inbound pulse and forward it to all FORWARD_URLS as POST JSON.
    Returns per-target summary.
    """
    if not session:
        return jsonify({
            "status": "error",
            "error": "requests not installed",
        }), 500

    payload = request.get_json(silent=True)

    if payload is None:
        payload = request.form.to_dict() or {
            "message": "ping"
        }

    headers = {}

    if FORWARD_TOKEN:
        headers["X-PULSE-TOKEN"] = FORWARD_TOKEN

    results = []

    for idx, target in enumerate(FORWARD_URLS):
        try:
            response = session.post(
                target,
                json=payload,
                headers=headers,
                timeout=10,
            )

            text_snippet = (
                response.text[:300]
                if response.text
                else ""
            )

            results.append({
                "url": target,
                "code": response.status_code,
                "text_snippet": text_snippet,
            })

            _log(
                f"receive_pulse: forwarded to "
                f"{target} -> {response.status_code}"
            )

        except Exception as exc:
            results.append({
                "url": target,
                "error": str(exc),
            })

            _log(
                f"receive_pulse: error forwarding to "
                f"{target}: {exc}"
            )

        # Small stagger to avoid hammering
        if (
            PER_TARGET_DELAY
            and idx != len(FORWARD_URLS) - 1
        ):
            time.sleep(PER_TARGET_DELAY)

    return jsonify({
        "status": "forwarded_to_multiple",
        "results": results,
    }), 200


# ------------------------
# Background auto-pinger
# ------------------------

def auto_ping_loop():
    """
    Daemon loop — posts to each FORWARD_URL at random intervals
    between MIN_INTERVAL and MAX_INTERVAL.
    """
    if not session:
        _log(
            "auto_ping: requests not available; "
            "auto pinger disabled"
        )
        return

    _log(
        "auto_ping: starting loop -> forwarding to "
        f"{len(FORWARD_URLS)} targets every "
        f"{MIN_INTERVAL}-{MAX_INTERVAL}s (random)"
    )

    while True:
        wait = random.uniform(
            MIN_INTERVAL,
            MAX_INTERVAL
        )

        _log(
            f"auto_ping: sleeping {wait:.2f}s"
        )

        time.sleep(wait)

        payload = {
            "source": "breathe",
            "timestamp": time.strftime(
                "%Y-%m-%dT%H:%M:%SZ",
                time.gmtime()
            ),
        }

        headers = {}

        if FORWARD_TOKEN:
            headers["X-PULSE-TOKEN"] = FORWARD_TOKEN

        for idx, target in enumerate(FORWARD_URLS):
            try:
                response = session.post(
                    target,
                    json=payload,
                    headers=headers,
                    timeout=10,
                )

                _log(
                    f"auto_ping: POST "
                    f"{target} -> "
                    f"{response.status_code}"
                )

            except Exception as exc:
                _log(
                    f"auto_ping: error posting to "
                    f"{target}: {exc}"
                )

            # Tiny stagger so multiple targets
            # don't get the exact same timestamp.
            if (
                PER_TARGET_DELAY
                and idx != len(FORWARD_URLS) - 1
            ):
                time.sleep(PER_TARGET_DELAY)


# Start pinger if enabled
if AUTO_PING:
    t = threading.Thread(
        target=auto_ping_loop,
        name="auto_ping",
        daemon=True,
    )
    t.start()
else:
    _log(
        "auto_ping: disabled "
        "(set AUTO_PING=true to enable)"
    )


# ------------------------
# CLI helper
# ------------------------

def send_once_and_exit():
    """Send one pulse to all FORWARD_URLS then exit."""
    if not requests:
        print(
            "requests not installed",
            file=sys.stderr
        )
        raise SystemExit(1)

    payload = {
        "source": "breathe-cli",
        "timestamp": time.strftime(
            "%Y-%m-%dT%H:%M:%SZ",
            time.gmtime()
        ),
    }

    headers = {}

    if FORWARD_TOKEN:
        headers["X-PULSE-TOKEN"] = FORWARD_TOKEN

    ok = []

    for target in FORWARD_URLS:
        try:
            response = session.post(
                target,
                json=payload,
                headers=headers,
                timeout=10,
            )

            print(
                f"POST {target} -> "
                f"{response.status_code}"
            )

            ok.append(
                (target, response.status_code)
            )

        except Exception as exc:
            print(
                f"ERROR posting to "
                f"{target}: {exc}",
                file=sys.stderr
            )

            ok.append(
                (target, str(exc))
            )

    raise SystemExit(
        0
        if any(
            isinstance(status, int)
            and status < 400
            for _, status in ok
        )
        else 2
    )


# ------------------------
# Compatibility pulse endpoint
# ------------------------

@app.route("/pulse_receiver", methods=["POST"])
def pulse_receiver():
    """
    Compatibility endpoint so other services can ping this app.
    """
    payload = (
        request.get_json(silent=True)
        or {"message": "ping"}
    )

    _log(
        "pulse_receiver: received ping ->",
        payload
    )

    return jsonify({
        "status": "received",
        "service": "breathe-xozy",
        "timestamp": time.time(),
        "echo": payload,
    }), 200


# ------------------------
# Run
# ------------------------

if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser()

    parser.add_argument(
        "--once",
        action="store_true",
        help=(
            "Send one pulse to all "
            "FORWARD_URLS then exit"
        ),
    )

    args = parser.parse_args()

    if args.once:
        send_once_and_exit()

    port = int(
        os.environ.get("PORT", 5001)
    )

    # Dev server for local testing;
    # in production use gunicorn.
    app.run(
        host="0.0.0.0",
        port=port
    )
