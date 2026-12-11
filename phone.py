"""Push alerts to Atharva's iPhone through the free ntfy app (https://ntfy.sh).

"Apollo, turn on phone alerts" makes a private random topic name. Install ntfy on the iPhone and
subscribe to that topic; urgent things found while you're away then arrive as notifications.
"""
import secrets

import requests

import config


def enabled():
    return bool(config.get_setting("phone_alerts") and config.get_setting("ntfy_topic"))


def turn_on():
    topic = config.get_setting("ntfy_topic")
    if not topic:
        topic = f"apollo-{config.USER_NAME.lower()}-{secrets.token_hex(5)}"
        config.set_setting("ntfy_topic", topic)
    config.set_setting("phone_alerts", True)
    return topic


def turn_off():
    config.set_setting("phone_alerts", False)


def send(title, message, urgent=False, force=False):
    """Returns True if the alert went out."""
    if not (enabled() or force):
        return False
    topic = config.get_setting("ntfy_topic")
    if not topic:
        return False
    try:
        r = requests.post(f"{config.NTFY_SERVER}/{topic}", data=message.encode("utf-8"), timeout=10,
                          headers={"Title": title.encode("ascii", "ignore").decode() or "APOLLO",
                                   "Priority": "high" if urgent else "default",
                                   "Tags": "rotating_light" if urgent else "bell"})
        return r.status_code < 300
    except requests.RequestException:
        return False
