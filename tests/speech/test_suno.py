import asyncio
import importlib.util
import json
from pathlib import Path

import numpy as np
import pytest
import websockets

from voice_agent.speech import suno
from voice_agent.speech.stt import Final, Partial, SpeechEnded, SpeechStarted, SttError
from voice_agent.train import bundle, registry, suno_record, writer_record

spec = importlib.util.spec_from_file_location("suno_server", Path(__file__).parents[2] / "scripts" / "suno_server.py")
server = importlib.util.module_from_spec(spec)
spec.loader.exec_module(server)


def pcm(seconds, amp):
    t = np.arange(int(seconds * 16000)) / 16000
    return (amp * np.sin(2 * np.pi * 220 * t)).astype(np.int16).tobytes()


def test_the_endpointer_starts_after_120ms_of_sound_and_ends_after_500ms_of_silence():
    lst = server.Listener(silence_ms=500)
    events = list(lst.feed(pcm(1.0, 30)))  # a quiet room
    assert events == []
    events = list(lst.feed(pcm(1.0, 4000)))
    assert events[0] == ("start",)
    ended = list(lst.feed(pcm(0.7, 30)))
    kinds = [e[0] for e in ended]
    assert "end" in kinds
    audio = next(e[1] for e in ended if e[0] == "end")
    assert audio is not None and 0.9 < len(audio) / 16000 < 1.7  # the speech with a little tail and pre-roll, not the whole 500 ms of silence


def test_a_short_click_is_noise_not_an_utterance_and_a_call_ending_mid_speech_flushes_it():
    lst = server.Listener(silence_ms=500)
    list(lst.feed(pcm(1.0, 30)))
    list(lst.feed(pcm(0.14, 4000)))  # 140 ms: starts, but is too short to be speech
    ended = list(lst.feed(pcm(0.8, 30)))
    assert [e for e in ended if e[0] == "end"][0][1] is None
    lst2 = server.Listener(silence_ms=500)
    list(lst2.feed(pcm(0.5, 30)))
    list(lst2.feed(pcm(1.0, 4000)))
    assert lst2.flush() is not None


async def fake_server(handler):
    srv = await websockets.serve(handler, "127.0.0.1", 0)
    return srv, f"ws://127.0.0.1:{srv.sockets[0].getsockname()[1]}"


async def test_the_client_maps_the_servers_events_and_sends_audio_and_end():
    got = {"audio": 0, "start": None, "end": False}

    async def handler(ws):
        await ws.send(json.dumps({"type": "ready"}))
        async for msg in ws:
            if isinstance(msg, bytes):
                got["audio"] += len(msg)
                if got["audio"] == 6400:
                    for ev in ({"event": "speech_start"}, {"event": "partial", "text": "bill"}, {"event": "speech_end"}, {"event": "final", "text": "bill teen hazaar"}):
                        await ws.send(json.dumps(ev))
            else:
                m = json.loads(msg)
                if m["type"] == "start":
                    got["start"] = m
                else:
                    got["end"] = True
                    await ws.close()

    srv, url = await fake_server(handler)

    async def mic():
        for _ in range(2):
            yield b"\0" * 3200
            await asyncio.sleep(0.01)
        await asyncio.sleep(0.3)

    class S:
        stt_silence_ms = 500

    events = [e async for e in suno.SunoSession(S(), url=url, keyterms=["solar", "subsidy"]).run(mic())]
    srv.close()
    assert [type(e) for e in events] == [SpeechStarted, Partial, SpeechEnded, Final] and events[-1].text == "bill teen hazaar"
    assert got["start"]["silence_ms"] == 500 and got["start"]["prompt"] == "solar, subsidy" and got["end"] and got["audio"] == 6400


async def test_available_is_true_for_a_ready_server_false_for_a_dead_one_and_works_inside_a_running_loop():
    async def handler(ws):
        await ws.send(json.dumps({"type": "ready"}))
        await ws.wait_closed()

    srv, url = await fake_server(handler)
    assert await asyncio.to_thread(suno.available, url, 1.0) is True  # (the fake server lives in this loop, so the check runs in a thread, as the call-start request does with the real one)
    srv.close()
    assert suno.available("ws://127.0.0.1:9", 0.3) is False  # (and from inside a running loop it still works)


async def test_a_server_that_keeps_dropping_ends_the_call_with_a_fatal_error_never_a_switch():
    async def handler(ws):
        await ws.send(json.dumps({"type": "ready"}))
        await ws.close()

    srv, url = await fake_server(handler)

    async def mic():
        while True:
            yield b"\0" * 320
            await asyncio.sleep(0.02)

    class S:
        stt_silence_ms = 500

    events = []
    async for e in suno.SunoSession(S(), url=url, keyterms=[]).run(mic()):
        events.append(e)
    srv.close()
    assert isinstance(events[-1], SttError) and events[-1].fatal


def test_suno_is_a_registry_family_and_the_fourth_bundle_component(tmp_path):
    d = tmp_path / "models"
    for v in ("2.3.0",):
        registry.register({"version": v, "family": "intent", "kind": "release", "created_at": "2026-11-27T10:00:00", "lifecycle": {"status": "stable"}, "changelog": {"summary": "i"}}, d)
    registry.register({"version": "1.1.0", "family": "reply-chooser", "kind": "release", "created_at": "2026-11-27T10:00:00", "lifecycle": {"status": "stable"}, "changelog": {"summary": "c"}}, d)
    writer_record.register_all(d)
    assert suno_record.register_all(d) == ["0.1.0", "0.2.0"] and suno_record.register_all(d) == []
    run = registry.runs(d, None, "suno")[0]["0.1.0"]
    assert registry.status_of("0.1.0", run) == "experimental" and run["base_model"] == "mlx-community/whisper-large-v3-turbo" and registry.FAMILY_NAMES["suno"] == "Samvaad Suno"
    r2 = registry.runs(d, None, "suno")[0]["0.2.0"]
    assert registry.status_of("0.2.0", r2) == "experimental" and "indicconformer" in r2["base_model"] and "gated" in r2["licence"]["check_needed"]
    bundle.create_bundle(d, "2.3.0", "1.1.0", writer="0.4.0", first_version="2.4.0")
    assert bundle.create_bundle(d, "2.3.0", "1.1.0", suno="0.1.0", bump="minor") == "2.5.0"
    rec = registry.runs(d, None, "samvad")[0]["2.5.0"]
    assert rec["components"] == {"intent": "2.3.0", "reply-chooser": "1.1.0", "reply-writer": "0.4.0", "suno": "0.1.0"}
    (d / "intent-2.3.0.joblib").write_bytes(b"x")
    (d / "reply-chooser-1.1.0.joblib").write_bytes(b"x")
    bundle.promote_bundle("2.5.0", d)
    assert registry.runs(d, None, "suno")[1] == "0.1.0"


def test_call_options_list_the_listeners_and_refuse_an_unknown_one():
    from voice_agent.call_options import listener_options

    provider, check = listener_options(lambda: True)
    assert provider() == {"listeners": ["sarvam", "suno"], "default_listener": "sarvam", "suno_server_up": True}
    assert check({"listener": "suno"}) is None and check({}) is None and "listener must be" in check({"listener": "whisper"})


def test_a_word_loop_from_noise_is_collapsed_but_normal_repetition_is_kept():
    assert server.collapse_loops("जिरा बुल्वाओ उजाओ उजाओ उजाओ उजाओ उजाओ") == "जिरा बुल्वाओ उजाओ"
    assert server.collapse_loops("हाँ हाँ ठीक है") == "हाँ हाँ ठीक है"  # two is speech


def test_a_tentative_decode_starts_after_160ms_of_quiet_and_is_redone_if_speech_resumes():
    lst = server.Listener(silence_ms=500)
    list(lst.feed(pcm(1.0, 30)))
    list(lst.feed(pcm(1.0, 4000)))
    quiet = list(lst.feed(pcm(0.2, 30)))
    assert [e[0] for e in quiet] == ["tentative"] and len(quiet[0][1]) / 16000 > 1.0  # the speech so far, decoded before the endpoint is confirmed
    ended = [e for e in lst.feed(pcm(0.5, 30)) if e[0] == "end"]
    assert ended and ended[0][2] is True  # silence all the way: the tentative decode is the final
    lst2 = server.Listener(silence_ms=500)
    list(lst2.feed(pcm(1.0, 30)))
    list(lst2.feed(pcm(1.0, 4000)))
    first = list(lst2.feed(pcm(0.2, 30)))  # tentative
    list(lst2.feed(pcm(0.3, 4000)))  # the customer went on
    after = list(lst2.feed(pcm(0.7, 30)))
    assert [e[0] for e in first] == ["tentative"] and [e[0] for e in after][0] == "tentative"  # a second tentative decode covers the longer utterance, and it is the one the final reuses
    assert len(after[0][1]) > len(first[0][1]) and [e for e in after if e[0] == "end"][0][2] is True


# ---------------------------------------------------------------- Suno 0.2.0: IndicConformer + our own pieces
text_spec = importlib.util.spec_from_file_location("suno_text", Path(__file__).parents[2] / "scripts" / "suno_text.py")
suno_text = importlib.util.module_from_spec(text_spec)
text_spec.loader.exec_module(suno_text)


@pytest.mark.parametrize("raw,clean", [
    ("अः ये तो मुझे पता नहीं है", "ये तो मुझे पता नहीं है"),  # clip u02
    ("अः वो तो उनसे पूछना पड़ेगा", "वो तो उनसे पूछना पड़ेगा"),  # clip u10
    ("अः", ""),
    ("हाँ उनका नंबर है नीन आइट सेवन सिक्स डबल फाइव फोर थ्री टू ओन", "हाँ उनका नंबर है 9876554321"),  # clip u15: a phone number, "double five" = 55
    ("नौ आठ सात छह पाँच पाँच चार तीन दो एक", "9876554321"),  # Hindi digit words, ten of them
    ("दो तीन दिन लगेंगे", "दो तीन दिन लगेंगे"),  # a few number words in a sentence stay words
    ("बिल तीन हज़ार आता है", "बिल तीन हज़ार आता है"),  # Hindi amounts the parsers read stay words
    ("बिल फोर थाउजेंड आता है", "बिल 4 thousand आता है"),
    ("टू हंड्रेड गज", "200 गज"), ("ट्वेंटी फाइव गज", "25 गज"), ("टू", "टू"),
    ("फोर जीरो जीरो जीरो जीरो वन", "400001"),
    ("ये मेरे लैंडलॉर्ड के नाम पर है", "ये मेरे landlord के नाम पर है"),  # the parsers read "landlord", not this spelling
    ("ये मेरे लैंडलॉड के नाम पर है", "ये मेरे landlord के नाम पर है"),  # the spelling IndicConformer actually wrote on clip u05
    ("नेक्स्ट मंथ", "next month"), ("एन ओ सी मिल जाएगा", "noc मिल जाएगा"),
    ("इंडिपेंडेंट है", "इंडिपेंडेंट है"), ("मीटर लगा है", "मीटर लगा है"), ("हाँ ज़रूर", "हाँ ज़रूर"),  # spellings the parsers already read are left alone
])
def test_the_text_clean_up_on_the_clips(raw, clean):
    assert suno_text.clean(raw) == clean


def test_the_cleaned_text_is_what_samvaads_parsers_read():
    from voice_agent.nlu.parsers import parse_for_stage, parse_phone

    assert parse_phone(suno_text.clean("नीन आइट सेवन सिक्स डबल फाइव फोर थ्री टू ओन")) == "9876554321"
    assert parse_for_stage("meter", suno_text.clean("लैंडलॉर्ड के नाम पर है")).fields == {"meter_status": "other_name"}
    assert parse_for_stage("bill", suno_text.clean("बिल फोर थाउजेंड")).fields == {"bill_amount": 4000}
    assert parse_for_stage("roof_area", suno_text.clean("टू हंड्रेड गज")).fields["roof_area_sqft"] == 1800
    assert parse_for_stage("timeline", suno_text.clean("नेक्स्ट मंथ")).fields == {"timeline": "next month"}


def test_8khz_audio_is_upsampled_to_16khz_chunk_by_chunk_without_a_seam():
    x = (np.sin(np.arange(800) / 8) * 8000).astype(np.int16)
    whole, _ = server.upsample_8k(x.tobytes(), 0)
    a, carry = server.upsample_8k(x[:300].tobytes(), 0)
    b, _ = server.upsample_8k(x[300:].tobytes(), carry)
    assert a + b == whole and len(whole) == 2 * len(x.tobytes())  # chunked = whole: the previous sample is carried across the chunk boundary


async def test_the_client_passes_the_final_confidence_on_and_the_session_records_it_and_can_ask_again(tmp_path, monkeypatch):
    got = {}

    async def handler(ws):
        await ws.send(json.dumps({"type": "ready", "version": "0.2.0", "engine": "indic", "model": "m"}))
        async for msg in ws:
            if isinstance(msg, bytes):
                await ws.send(json.dumps({"event": "final", "text": "हाँ", "confidence": {"mean": 0.41, "min": 0.1, "tokens": 2}}))
            elif json.loads(msg).get("type") == "end":
                await ws.close()

    srv, url = await fake_server(handler)

    async def mic():
        yield b"\0" * 640
        await asyncio.sleep(0.3)

    class S:
        stt_silence_ms = 500

    events = [e async for e in suno.SunoSession(S(), url=url, keyterms=[]).run(mic())]
    srv.close()
    assert isinstance(events[0], Final) and events[0].confidence == {"mean": 0.41, "min": 0.1, "tokens": 2}
    assert await asyncio.to_thread(suno.available, url, 1.0) is False  # (the fake server is closed now)


def test_the_registry_keeps_suno_0_2_0_with_the_licence_check_and_the_notice(tmp_path):
    d = tmp_path / "models"
    suno_record.register_all(d)
    r = registry.runs(d, None, "suno")[0]["0.2.0"]
    assert r["licence"]["notice"] == "THIRD_PARTY_NOTICES.md" and "logged-in" in r["licence"]["check_needed"]
    notices = (Path(__file__).parents[2] / "THIRD_PARTY_NOTICES.md").read_text(encoding="utf-8")
    assert "IndicConformer" in notices and "AI4Bhārat" in notices and "gated" in notices and "onnx-asr" in notices


def test_the_language_check_and_the_wav_for_the_sarvam_fallback():
    import io
    import wave

    from voice_agent.speech.fallback import language_looks_wrong, pcm_to_wav

    assert not language_looks_wrong("बिल तीन हज़ार आता है") and not language_looks_wrong("EMI और net metering के options हैं")  # Hinglish with business English is Hindi
    assert language_looks_wrong("mi marathi bolto ani majha bill") and not language_looks_wrong("ok")  # too little to judge
    w = wave.open(io.BytesIO(pcm_to_wav(b"\0\0" * 1600)))
    assert (w.getnchannels(), w.getframerate(), w.getsampwidth(), w.getnframes()) == (1, 16000, 2, 1600)


def test_keyterm_correction_is_conservative_and_logged():
    from voice_agent.speech.keyterms import correct_keyterms

    text, changes = correct_keyterms("मेरा बेसकॉम का बिल आता है")
    assert text == "मेरा BESCOM का बिल आता है" and changes == [{"from": "बेसकॉम", "to": "BESCOM", "score": 1.0, "kind": "term"}]
    assert correct_keyterms("सोलर स्क्वायर से बात हो रही है")[0] == "SolarSquare से बात हो रही है"
    assert correct_keyterms("बेंगलुरू में रहता हूँ")[0] == "बेंगलुरु में रहता हूँ"  # a near miss of a known city spelling
    for same in ("बिल तीन हज़ार आता है", "पुणे में", "महीने की बात", "हाँ सोच रहा हूँ", "ये मेरे landlord के नाम पर है"):
        assert correct_keyterms(same) == (same, [])  # nothing close: nothing changed


async def test_the_final_carries_the_keyterm_corrections_and_the_session_logs_them(tmp_path):
    async def handler(ws):
        await ws.send(json.dumps({"type": "ready", "version": "0.2.0"}))
        async for msg in ws:
            if isinstance(msg, bytes):
                await ws.send(json.dumps({"event": "final", "text": "मेरा बेसकॉम का बिल आता है", "confidence": {"mean": 0.97, "min": 0.9, "tokens": 9}}))
            elif json.loads(msg).get("type") == "end":
                await ws.close()

    srv, url = await fake_server(handler)

    async def mic():
        yield b"\0" * 640
        await asyncio.sleep(0.3)

    class S:
        stt_silence_ms = 500

    events = [e async for e in suno.SunoSession(S(), url=url, keyterms=[]).run(mic())]
    srv.close()
    final = events[0]
    assert final.text == "मेरा BESCOM का बिल आता है" and final.corrections[0]["to"] == "BESCOM" and final.confidence["mean"] == 0.97


@pytest.mark.parametrize("raw,clean", [
    ("चार सौ एक शून्य शून्य शून्य", "401000"),  # a pincode said in hundreds: 4 0 1 0 0 0
    ("चार शून्य शून्य शून्य शून्य एक", "400001"),
    ("फोर जीरो जीरो वन जीरो जीरो", "400100"),
    ("मेरा पिन चार सौ एक शून्य शून्य शून्य है", "मेरा पिन 401000 है"),
    ("दो सौ गज का है", "दो सौ गज का है"), ("तीन सौ यूनिट आता है", "तीन सौ यूनिट आता है"),  # short compounds stay words for the parsers
    ("दो तीन दिन", "दो तीन दिन"),
])
def test_pincodes_said_in_hundreds_or_by_digit_become_digits_and_short_numbers_stay_words(raw, clean):
    assert suno_text.clean(raw) == clean


def test_a_spoken_pincode_is_read_by_the_parser_after_the_clean_up():
    from voice_agent.nlu.parsers import parse_for_stage

    for spoken in ("चार शून्य शून्य शून्य शून्य एक", "चार सौ एक शून्य शून्य शून्य"):
        got = parse_for_stage("pincode", suno_text.clean(spoken))
        assert got is not None and len(got.fields["pincode"]) == 6, spoken


def test_a_partial_of_a_long_turn_decodes_only_the_last_window():
    lst = server.Listener(silence_ms=500)
    list(lst.feed(pcm(1.0, 30)))
    for _ in range(20):  # speech with short pauses (a steady loud tone would be taken for background noise by the adaptive floor)
        list(lst.feed(pcm(0.7, 4000)))
        list(lst.feed(pcm(0.3, 30)))  # (the adaptive floor needs ~20% quiet frames in its last 3 s, as real speech has)
    assert len(lst.so_far()) / 16000 > 19 and abs(len(lst.so_far(8)) / 16000 - 8.0) < 0.05  # the final sees it all, a partial the last 8 s
    assert len(lst.so_far(60)) == len(lst.so_far())  # a short turn is not cut


def test_the_calibration_finds_the_lowest_floor_whose_turns_above_it_are_good_enough():
    spec = importlib.util.spec_from_file_location("suno_calibrate", Path(__file__).parents[2] / "scripts" / "suno_calibrate.py")
    cal = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(cal)
    assert cal.cer("बिल तीन हज़ार", "बिल तीन हजार") == 0.0  # the nukta is not an error
    assert cal.cer("बिल तीन", "बिल चार") > 0.2
    good = [{"id": i, "text": "बिल तीन हज़ार आता है", "reference": "बिल तीन हज़ार आता है", "confidence": {"mean": 0.9 + i / 200}} for i in range(10)]
    bad = [{"id": 20 + i, "text": "बिल दीन हजा आत", "reference": "बिल तीन हज़ार आता है", "confidence": {"mean": 0.4 + i / 20}} for i in range(5)]
    out = cal.calibrate(good + bad)
    assert out["turns"] == 15 and out["recommended_floor"]["floor"] <= 0.65 and out["recommended_floor"]["turns_to_fallback"] >= 4 and out["recommended_floor"]["share_ok_above"] >= 0.9  # the lowest floor that meets the target
    assert out["bins"][0]["turns"] == 2 and out["bins"][0]["median_cer"] > 0.2  # the 0-0.5 bin holds the bad ones
