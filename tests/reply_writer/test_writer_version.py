"""A call can name the Samvaad writer adapter version (A/B per call, TECH-91): its own server, the version in every turn's writer meta and in the call record's models."""
import asyncio

import pytest

from voice_agent.call_options import samvad_writes_options
from voice_agent.reply_writer import local_chat as lc
from voice_agent.reply_writer.local_chat import local_chat, up_versions, writer_url, writer_urls

from tests.reply_writer.test_samvad_backend import SEEN, _builder, server  # noqa: F401  (the fake local server and the session builder)


def test_the_version_urls_come_from_the_environment_and_a_port_means_the_default_host(monkeypatch):
    monkeypatch.delenv("SAMVAD_WRITER_URLS", raising=False)
    assert writer_urls() == {} and writer_url("0.4.1") is None
    monkeypatch.setenv("SAMVAD_WRITER_URLS", '{"0.4.1": ":8091", "0.4.2": "http://example.test:8092/"}')
    host = lc.DEFAULT_URL.rsplit(":", 1)[0]
    assert writer_urls() == {"0.4.1": host + ":8091", "0.4.2": "http://example.test:8092"} and writer_url("0.4.9") is None
    monkeypatch.setenv("SAMVAD_WRITER_URLS", "not json")
    assert writer_urls() == {}


def test_the_chat_names_its_version_in_every_turn_meta(server):  # noqa: F811
    chat = local_chat(server, version="0.4.2")
    chat([{"role": "user", "content": "u"}])
    assert chat.writer_version == "0.4.2" and chat.last_meta["writer_version"] == "0.4.2" and chat.last_meta["writer_url"] == server
    plain = local_chat(server)
    plain([{"role": "user", "content": "u"}])
    assert "writer_version" not in plain.last_meta  # the default server: nothing changes


def test_only_versions_whose_server_answers_are_listed(server, monkeypatch):  # noqa: F811
    monkeypatch.setenv("SAMVAD_WRITER_URLS", f'{{"0.4.1": "{server}", "0.4.2": "http://127.0.0.1:1"}}')
    assert up_versions(timeout_s=0.3) == ["0.4.1"]
    provider, _ = samvad_writes_options(lambda: True, versions=lambda: ["0.4.1"])
    assert provider()["writer_versions"] == ["0.4.1"]
    provider, _ = samvad_writes_options(lambda: False, versions=lambda: ["0.4.1"])
    assert provider()["writer_versions"] == []  # no Samvaad writer on this machine: no dropdown


def test_the_writer_turn_meta_carries_the_version(server):  # noqa: F811
    from types import SimpleNamespace

    from voice_agent.flow.record import CallRecord, Turn
    from voice_agent.nlu.responder import load_fact_sheet
    from voice_agent.personas import Persona
    from voice_agent.samvad_writer import SamvadWriter

    writer = SamvadWriter(local_chat(server, version="0.4.1"), Persona(id="pari", name="Pari", gender="female", style={"name": "Pari", "style": []}), load_fact_sheet(), index=None)
    record = CallRecord(call_id="c", lead_name="x", started_at=0.0)
    record.turns = [Turn("bot", "बिल कितना आता है?", 0), Turn("customer", "बहुत महँगा है", 1, intent="objection", detected="price")]
    asyncio.run(writer.write([SimpleNamespace(line_id="rebuttal_price", text="x")], record))
    assert writer.last_meta["writer_version"] == "0.4.1" and writer.last_meta["writer_url"] == server


def test_the_call_builds_with_its_version_and_the_record_names_it(monkeypatch, tmp_path, server):  # noqa: F811
    build = _builder(monkeypatch, tmp_path)
    monkeypatch.setenv("SAMVAD_WRITER_URLS", f'{{"0.4.1": "{server}"}}')
    session = build(samvad_writes=True, writer_backend="samvad", writer_version="0.4.1")
    assert session.writer.chat.backend == "samvad" and session.writer.chat.writer_version == "0.4.1"
    assert session.models_info["writer_version"] == "0.4.1" and session.models_info["writer_url"] == server  # the call record's models


def test_an_unknown_or_down_version_falls_back_as_a_down_server_does(monkeypatch, tmp_path):
    build = _builder(monkeypatch, tmp_path)
    monkeypatch.setenv("SAMVAD_WRITER_URLS", '{"0.4.1": "http://127.0.0.1:1"}')
    unknown = build(samvad_writes=True, writer_backend="samvad", writer_version="9.9.9").writer
    assert getattr(unknown.chat, "backend", "sarvam") == "sarvam" and unknown.pre_attempts[0] == {"backend": "samvad", "reason": "unknown_version:9.9.9"}
    down = build(samvad_writes=True, writer_backend="samvad", writer_version="0.4.1").writer
    assert getattr(down.chat, "backend", "sarvam") == "sarvam" and down.pre_attempts[0]["reason"] == "unavailable:0.4.1"
    monkeypatch.setenv("SARVAM_LLM", "off")
    assert build(samvad_writes=True, writer_backend="samvad", writer_version="9.9.9").writer is None  # no Samvaad, no Sarvam: the script line, as today
    monkeypatch.setenv("SARVAM_LLM", "on")


def test_the_start_call_request_takes_a_plain_version_only():
    from voice_agent.app.server import StartCall

    assert StartCall(lead_name="x", writer_version="0.4.2").writer_version == "0.4.2" and StartCall(lead_name="x").writer_version is None
    for bad in ("../x", "http://evil", "0.4.2 ", ""):
        with pytest.raises(Exception):
            StartCall(lead_name="x", writer_version=bad)
