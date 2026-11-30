import numpy as np

from voice_agent.audio.tidy import FLOOR_DBFS, tidy, untouched

RATE = 24000


def padded(lead_s, body_s, tail_s):
    return np.concatenate([np.zeros(int(lead_s * RATE), np.int16), np.full(int(body_s * RATE), 8000, np.int16), np.zeros(int(tail_s * RATE), np.int16)])


def test_trims_tail_to_60ms_and_lead_to_15ms():
    out = tidy(padded(0.03, 1.0, 0.12), RATE, trim_lead=True, trim_tail=True)
    assert len(out) == int(0.015 * RATE) + RATE + int(0.06 * RATE)


def test_only_the_requested_side_is_trimmed():
    pcm = padded(0.03, 1.0, 0.12)
    assert len(tidy(pcm, RATE, trim_tail=True)) == int(0.03 * RATE) + RATE + int(0.06 * RATE)
    assert len(tidy(pcm, RATE, trim_lead=True)) == int(0.015 * RATE) + RATE + int(0.12 * RATE)
    assert tidy(pcm, RATE) is pcm


def test_short_silence_is_not_extended_and_silence_only_audio_is_kept():
    pcm = padded(0.005, 1.0, 0.02)
    assert len(tidy(pcm, RATE, trim_lead=True, trim_tail=True)) == len(pcm)
    quiet = np.zeros(RATE, np.int16)
    assert tidy(quiet, RATE, trim_lead=True, trim_tail=True) is quiet
    assert FLOOR_DBFS < 0


def test_greeting_intro_and_pitch_are_never_touched():
    for line in ("greet_identity_f", "intro_1", "pitch_visit", "pitch_visit_2"):
        assert untouched(line)
    assert not untouched("price_1") and not untouched(None)
