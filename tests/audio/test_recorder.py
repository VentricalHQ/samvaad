import wave

import numpy as np

from voice_agent.audio.recorder import Recorder


def test_recorder_writes_stereo(tmp_path):
    path = tmp_path / "r.wav"
    rec = Recorder(path)
    rec.add_bot(np.full(8000, 7, dtype=np.int16))  # 0.5 s
    for _ in range(10):  # 1 s of customer audio, 100 ms chunks
        rec.add_customer(np.full(1600, 3, dtype=np.int16).tobytes())
    rec.close()
    with wave.open(str(path), "rb") as w:
        assert w.getnchannels() == 2 and w.getframerate() == 16000
        assert w.getnframes() == 16000
        data = np.frombuffer(w.readframes(16000), dtype=np.int16).reshape(-1, 2)
    assert (data[:, 0] == 3).all()
    assert (data[:8000, 1] == 7).all() and (data[8000:, 1] == 0).all()


def test_bot_audio_outlasting_customer_is_flushed(tmp_path):
    path = tmp_path / "r.wav"
    rec = Recorder(path)
    rec.add_bot(np.ones(3200, dtype=np.int16))
    rec.add_customer(np.zeros(1600, dtype=np.int16).tobytes())
    rec.close()
    with wave.open(str(path), "rb") as w:
        assert w.getnframes() == 3200
