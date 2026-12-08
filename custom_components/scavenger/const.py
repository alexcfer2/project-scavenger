"""Scavenger for Home Assistant."""

from datetime import timedelta

DOMAIN = "scavenger"
EVENT = "scavenger_change"
EVERY = timedelta(minutes=5)
