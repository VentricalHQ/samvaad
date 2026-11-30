# Operator setup for a real call (Mac, browser phone toolbar)


The bot hears the customer and speaks through two virtual audio devices; the browser console
moves the audio between them and the backend.

1. **Install BlackHole 2ch and BlackHole 16ch** (`brew install --cask blackhole-2ch blackhole-16ch`), then restart the Mac's audio (or log out and in).
2. **System output = a Multi-Output Device.** In *Audio MIDI Setup* create a Multi-Output Device containing **BlackHole 2ch** and your **headphones**, and set it as the Mac's sound output. The customer's voice (played by the Ozonetel toolbar) then reaches both your headphones and BlackHole 2ch.
3. **Ozonetel toolbar microphone = BlackHole 16ch.** In Chrome, set the toolbar's microphone to BlackHole 16ch. Whatever the bot plays into BlackHole 16ch is what the customer hears.
4. **Console Audio panel:** input = **BlackHole 2ch** (hears the customer), output = **BlackHole 16ch** (the bot's voice goes to the toolbar mic). Allow microphone access when Chrome asks.
5. Open the console on **http://localhost:8765** or over **HTTPS**. Browsers only allow microphone access and output-device selection on those origins (Chromium-based browsers only).
6. Place a call to the test phone from the toolbar, enter the lead's name in the console and press *Start call*.

Checks before the demo: speak into the test phone and see the grey partial transcript move in the console; play a bot line and confirm the phone hears it clearly; confirm the recording of a test call has both channels (left = customer, right = bot). Use test numbers only, never real customers.

### Fallback: local mode (no phone line)

If the venue network or the toolbar fails: use the laptop mic and **headphones** (to avoid the bot hearing itself). In the console Audio panel pick the laptop microphone as input and the headphones as output, and set `MODE=local`. Same logic and same console; you play the customer yourself.

