"""Scanned devices are untrusted input (docs/THREAT-MODEL.md §4.1)."""

import json
from pathlib import Path

import jsonschema
import pytest
from pydantic import ValidationError

from scavenger.model.observations import Identifier, IdType, Kind, Observation, clean_data
from scavenger.sim.lab import SEGMENT, default_lab, network_scan, proxmox_scan

SCHEMA = Path(__file__).resolve().parents[2] / "schema" / "v1" / "observation.schema.json"


def obs(**kw):
    base = dict(collector="mdns", run="r", scope=SEGMENT, kind=Kind.NAME,
                subject=[Identifier(type=IdType.IPV4, value="10.20.0.9", scope=SEGMENT.id)])
    base.update(kw)
    return Observation(**base)


def test_control_characters_are_stripped_and_markup_kept_as_text():
    o = obs(data={"name": "<script>alert(1)</script>\x1b[31m\x00evil\r\n"})
    assert o.data["name"] == "<script>alert(1)</script>[31mevil"  # text, never interpreted


def test_long_values_are_truncated():
    o = obs(data={"banner": "A" * 10_000})
    assert len(o.data["banner"]) == 512


def test_deeply_nested_or_huge_payloads_are_bounded():
    deep = {"a": {"b": {"c": {"d": {"e": {"f": "too deep"}}}}}}
    assert clean_data(deep)["a"]["b"]["c"]["d"]["e"] is None
    many = {str(i): i for i in range(1000)}
    assert len(clean_data(many)) == 64


def test_identifiers_are_validated_and_normalised():
    assert Identifier(type=IdType.MAC, value="0c-11-22-aa-bb-cc").value == "0C:11:22:AA:BB:CC"
    assert Identifier(type=IdType.HOSTNAME, value="NAS.lan.").value == "nas.lan"
    with pytest.raises(ValidationError):
        Identifier(type=IdType.MAC, value="not-a-mac")
    with pytest.raises(ValidationError):
        Identifier(type=IdType.IPV4, value="10.20.0.999")


def test_unknown_fields_and_bad_collector_names_are_rejected():
    with pytest.raises(ValidationError):
        obs(collector="Bad Name; rm -rf")
    with pytest.raises(ValidationError):
        Observation.model_validate({**obs().model_dump(), "extra": 1})


def test_simulated_observations_match_the_public_schema():
    schema = json.loads(SCHEMA.read_text())
    lab = default_lab()
    from datetime import UTC, datetime
    t = datetime(2026, 1, 1, tzinfo=UTC)
    for o in network_scan(lab, "r", t) + proxmox_scan(lab, "r", t):
        jsonschema.validate(json.loads(o.model_dump_json(exclude_none=True)), schema)
