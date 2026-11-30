import asyncio

import numpy as np
import pytest

from voice_agent.audio.hub import AudioHub


class Clock:
    def __init__(self):
        self.now = 0.0

    def __call__(self):
        return self.now

    async def sleep(self, d):
        self.now += d
        await asyncio.sleep(0)


class Browser:
    """Records what the hub sends; `on_bytes` lets a test act while audio is flowing."""

    def __init__(self, clock):
        self.clock, self.bytes, self.json, self.on_bytes = clock, [], [], None

    async def send_bytes(self, data):
        self.bytes.append((self.clock.now, data))
        if self.on_bytes:
            self.on_bytes(len(self.bytes))

    async def send_json(self, msg):
        self.json.append(msg)


def setup(rate_samples=None):
    clock = Clock()
    hub = AudioHub(clock=clock, sleep=clock.sleep)
    browser = Browser(clock)
    hub.connect(browser.send_bytes, browser.send_json)
    return hub, browser, clock


def tone(seconds, rate):
    return np.full(int(seconds * rate), 100, dtype=np.int16)


async def test_format_sent_once_then_only_on_rate_change():
    hub, browser, _ = setup()
    await hub.player.play(tone(0.2, 24000), 24000)
    await hub.player.play(tone(0.2, 24000), 24000)
    assert browser.json == [{"type": "format", "rate": 24000}]
    await hub.player.play(tone(0.2, 16000), 16000)
    assert browser.json[-1] == {"type": "format", "rate": 16000} and len(browser.json) == 2


async def test_chunks_are_100ms_and_paced_with_200ms_lead():
    hub, browser, clock = setup()
    got16k = []
    hub.player.on_chunk = got16k.append
    fraction = await hub.player.play(tone(1.0, 24000), 24000)
    assert fraction == 1.0 and not hub.player.is_playing
    assert [len(d) for _, d in browser.bytes] == [2400 * 2] * 10
    times = [round(t, 3) for t, _ in browser.bytes]
    assert times == [0, 0, 0, 0.1, 0.2, 0.3, 0.4, 0.5, 0.6, 0.7]  # 200 ms ahead of real time
    assert round(clock.now, 3) == 1.0  # play() returns when the audio has finished
    assert len(got16k) == 10 and all(len(c) == 1600 for c in got16k)  # recorder gets 16 kHz


async def test_partial_last_chunk():
    hub, browser, _ = setup()
    await hub.player.play(tone(0.25, 16000), 16000)
    assert [len(d) for _, d in browser.bytes] == [3200, 3200, 1600]


async def test_stop_interrupts_play_and_sends_stop():
    hub, browser, clock = setup()
    browser.on_bytes = lambda n: hub.player.stop() if n == 6 else None  # chunk 5 is sent at t=0.3
    fraction = await hub.player.play(tone(1.0, 24000), 24000)
    await asyncio.sleep(0)
    assert 0.25 < fraction < 0.35
    assert len(browser.bytes) == 6
    assert {"type": "stop"} in browser.json
    assert not hub.player.is_playing


async def test_stop_when_idle_sends_nothing():
    hub, browser, _ = setup()
    hub.player.stop()
    await asyncio.sleep(0)
    assert browser.json == []


async def test_feed_mic_to_chunks_and_new_stream_drops_old():
    hub, _, _ = setup()
    old = hub.mic_factory()
    hub.feed_mic(b"a" * 3200)
    mic = hub.mic_factory()  # new stream: the queued "a" chunk is gone
    hub.feed_mic(b"b" * 3200)
    hub.feed_mic(b"c" * 3200)
    it = mic.chunks()
    assert await it.__anext__() == b"b" * 3200
    assert await it.__anext__() == b"c" * 3200
    assert [c async for c in old.chunks()] == [b"a" * 3200]  # old stream was ended, not fed the new audio


async def test_disconnect_ends_mic_stream():
    hub, _, _ = setup()
    mic = hub.mic_factory()
    consumer = asyncio.create_task(_collect(mic))
    hub.feed_mic(b"x" * 3200)
    await asyncio.sleep(0)
    hub.disconnect()
    assert await asyncio.wait_for(consumer, 1) == [b"x" * 3200]
    assert hub.connected is False


async def _collect(mic):
    return [c async for c in mic.chunks()]


async def test_disconnect_mid_play_returns_zero():
    hub, browser, _ = setup()
    browser.on_bytes = lambda n: hub.disconnect() if n == 4 else None
    assert await hub.player.play(tone(1.0, 24000), 24000) == 0.0
    assert not hub.player.is_playing


async def test_play_when_not_connected_returns_zero_and_mic_ends():
    hub = AudioHub()
    assert await hub.player.play(tone(0.2, 24000), 24000) == 0.0
    assert [c async for c in hub.mic_factory().chunks()] == []


async def test_send_failure_counts_as_disconnect():
    hub, browser, _ = setup()

    async def broken(data):
        raise ConnectionError("socket closed")

    hub.connect(broken, browser.send_json)
    assert await hub.player.play(tone(0.5, 24000), 24000) == 0.0
    assert hub.connected is False


async def test_playback_has_headroom_so_loud_audio_does_not_clip():
    hub, browser, _ = setup()
    got16k = []
    hub.player.on_chunk = got16k.append
    loud = np.full(24000, 32767, dtype=np.int16)  # full scale for 1 s
    loud[::2] = -32768
    await hub.player.play(loud, 24000)
    sent = np.concatenate([np.frombuffer(d, dtype=np.int16) for _, d in browser.bytes])
    assert hub.player.gain == 0.7  # about -3 dB
    assert np.abs(sent).max() <= round(32768 * 0.7)
    assert np.abs(sent).max() > 0.69 * 32768  # scaled, not silenced
    assert np.abs(np.concatenate(got16k)).max() <= round(32768 * 0.7) + 1  # the recording matches what is heard


async def test_gain_is_applied_exactly_and_input_is_untouched():
    hub, browser, _ = setup()
    pcm = np.full(1600, 10000, dtype=np.int16)
    await hub.player.play(pcm, 16000)
    sent = np.frombuffer(browser.bytes[0][1], dtype=np.int16)
    assert (sent == 7000).all() and (pcm == 10000).all()


async def test_play_returns_early_when_another_line_follows():
    hub, _, clock = setup()
    fraction = await hub.player.play(tone(1.0, 24000), 24000, lead_next=0.12)
    assert fraction == 1.0 and round(clock.now, 3) == 0.88  # back 120 ms before the audio ends
