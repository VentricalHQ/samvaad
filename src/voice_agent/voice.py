"""How what the agent says reaches the customer. A call has one Voice. Today there is one: text only. Samvaad Bolo (ITT-111) will be the second, and
nothing else in the call has to change when it arrives.

A voice that speaks has `speaks = True` and `async synth(text, tone) -> (pcm int16 mono, sample rate)`. The call plays that audio on the same player the scripted
calls use. A voice that does not speak has `speaks = False` and the call only writes the words into the transcript.
"""


class TextVoice:
    """No audio: the transcript is the output. Used while Samvaad Bolo does not exist. No text-to-speech is ever asked for."""

    speaks = False
    name = "text"


class NoTts:
    """Stands in for a text-to-speech client in a call that must never use one (an instruction-led call: Sarvam's text-to-speech is off).
    Anything that tries to use it fails at once, so a stray call to a paid voice cannot go unnoticed."""

    voice_key = "none"

    def __getattr__(self, name: str):
        raise AttributeError(f"text-to-speech is off in an instruction-led call (something asked for .{name})")
