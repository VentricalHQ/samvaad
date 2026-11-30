"""Local speech-to-text helpers: filters, agent-channel detection and the merge of two channels into turns (no model here)."""
import numpy as np
import pytest

from voice_agent.ingest import local_asr as la


def seg(start, end, text, **kw):
    return {"start": start, "end": end, "text": text, **kw}


def test_resample_and_split_a_stereo_array():
    x = np.zeros((16000, 2), dtype="float32")
    x[:, 0] = 0.5
    chans = la.split_channels(x, 8000)
    assert len(chans) == 2 and chans[0].shape[0] == 32000 and abs(float(chans[0].mean()) - 0.5) < 0.01 and float(np.abs(chans[1]).max()) < 1e-6
    mono = la.split_channels(np.zeros(8000, dtype="float32"), 8000)
    assert len(mono) == 1


def test_a_segment_over_silence_is_dropped_as_a_hallucination():
    audio = np.concatenate([np.zeros(16000), 0.2 * np.sin(np.linspace(0, 400, 16000))]).astype("float32")      # 1 s silence, then 1 s of tone
    kept = la.clean_segments([seg(0.0, 1.0, "Thank you for watching"), seg(1.0, 2.0, "नमस्ते")], audio)
    assert [s["text"] for s in kept] == ["नमस्ते"]


def test_unlikely_or_looping_segments_are_dropped():
    audio = (0.2 * np.sin(np.linspace(0, 4000, 16000 * 10))).astype("float32")
    segs = [seg(0, 1, "हां जी", no_speech_prob=0.9, avg_logprob=-1.5),                    # probably not speech
            seg(1, 2, "ठीक है", no_speech_prob=0.05, avg_logprob=-0.3),                    # fine
            seg(2, 3, "आ" * 40, compression_ratio=3.5),                                    # a repetition loop
            seg(3, 4, "   "),                                                              # empty
            seg(4, 5, "ठीक है", no_speech_prob=0.1, avg_logprob=-0.4)]
    assert [s["start"] for s in la.clean_segments(segs, audio)] == [1, 4]


def test_the_agent_is_the_channel_that_introduces_itself():
    a = [seg(0.5, 3.0, "हैलो नमस्ते मैं सोलर स्क्वायर से बोल रही हूं")]
    c = [seg(0.2, 0.9, "हेलो")]
    assert la.agent_channel([a, c]) == 0 and la.agent_channel([c, a]) == 1
    # no keywords at all: the channel that speaks first is the agent (outbound calls start with the caller)
    assert la.agent_channel([[seg(0.4, 1, "जी")], [seg(2.0, 3, "हां")]]) == 0
    assert la.agent_channel([[seg(3.0, 4, "जी")], [seg(1.0, 2, "हां")]]) == 1
    assert la.agent_channel([[], [seg(1, 2, "हां")]]) == 1


def test_merge_orders_by_time_and_joins_a_speakers_consecutive_segments():
    agent = [seg(0, 2, "नमस्ते"), seg(2.2, 4, "मैं सोलर स्क्वायर से"), seg(10, 12, "आपका बिल कितना आता है")]
    cust = [seg(5, 7, "हां बोलिए"), seg(7.3, 8, "जी")]
    turns = la.merge([agent, cust], agent_idx=0)
    assert [(t["role"], t["text"]) for t in turns] == [("agent", "नमस्ते मैं सोलर स्क्वायर से"), ("customer", "हां बोलिए जी"), ("agent", "आपका बिल कितना आता है")]
    assert turns[0]["start_s"] == 0 and turns[0]["end_s"] == 4 and turns[1]["start_s"] == 5
    assert la.merge([agent, cust], agent_idx=1)[0]["role"] == "customer"                      # channels swapped
    assert la.merge([[], []], 0) == []


# ---------------------------------------------------------------- silence skipping

def tone(seconds, amp=0.2):
    return (amp * np.sin(np.linspace(0, 2000 * seconds, int(la.RATE * seconds)))).astype("float32")


def silence(seconds):
    return np.zeros(int(la.RATE * seconds), dtype="float32")


def test_speech_regions_find_the_voiced_parts_and_merge_short_gaps():
    audio = np.concatenate([silence(2), tone(3), silence(0.5), tone(2), silence(5), tone(1.5), silence(2)])
    regions = la.speech_regions(audio)
    assert len(regions) == 2                                                                        # the 0.5 s gap is bridged, the 5 s gap is not
    (a0, a1), (b0, b1) = regions
    assert 1.6 <= a0 <= 2.0 and 7.5 <= a1 <= 8.0 and 12.2 <= b0 <= 12.6 and 14.0 <= b1 <= 14.5      # padded a little around 2-7.5 and 12.5-14
    assert la.speech_regions(silence(10)) == []


def test_compact_drops_the_silence_and_maps_times_back():
    audio = np.concatenate([silence(10), tone(2), silence(20), tone(3), silence(10)])             # speech at 10-12 and 32-35
    regions = la.speech_regions(audio)
    short, to_original = la.compact(audio, regions)
    assert len(short) < len(audio) / 3
    first, second = regions
    assert abs(to_original(0.0) - first[0]) < 0.05                                                   # the start of the compact audio is the first region's start
    gap = la.GAP_S
    second_start_in_short = (first[1] - first[0]) + gap
    assert abs(to_original(second_start_in_short + 0.5) - (second[0] + 0.5)) < 0.05                  # half a second into the second region
    assert abs(to_original(10_000) - second[1]) < 0.05                                               # beyond the end: the last region's end


def test_a_channel_with_no_speech_gives_no_segments(monkeypatch):
    called = []
    monkeypatch.setattr(la, "transcribe_channel", lambda *a, **k: called.append(1) or [])
    assert la.transcribe_speech(silence(5)) == [] and not called                                     # the model is not even run


def test_transcribe_channel_uses_the_tuned_settings_and_calls_default_to_full_audio(monkeypatch):
    import sys
    import types

    seen = []
    fake = types.ModuleType("mlx_whisper")
    fake.transcribe = lambda audio, **kw: seen.append((len(audio), kw)) or {"segments": [{"start": 0.0, "end": 1.0, "text": "हां"}]}
    monkeypatch.setitem(sys.modules, "mlx_whisper", fake)
    audio = tone(2)
    assert la.transcribe_channel(audio)[0]["text"] == "हां"
    kw = seen[0][1]
    assert kw["condition_on_previous_text"] is False and kw["no_speech_threshold"] == 0.5 and kw["logprob_threshold"] == -0.8
    assert kw["compression_ratio_threshold"] == 2.0 and kw["temperature"] == (0.0, 0.2, 0.4) and kw["language"] == "hi"
    # transcribe_call decodes the whole channel (no silence skipping) unless asked: the silence-skipping mode produced loops and merged turns
    stereo = np.stack([audio, audio], axis=1)
    monkeypatch.setattr(la, "load_audio", lambda path: (stereo, la.RATE))
    seen.clear()
    la.transcribe_call("x.mp3")
    assert [n for n, _ in seen] == [len(audio), len(audio)]
