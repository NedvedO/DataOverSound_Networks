# Data over Sound

A small acoustic modem in Python. Text is sent from a speaker to a microphone
using binary FSK (frequency-shift keying): each bit is played as one of two tones.

| bit | tone |
|-----|------|
| 1   | 1200 Hz |
| 0   | 2200 Hz |

The default speed is 50 baud (50 bits per second). Settings are at the top of `modem.py`.

## Setup

```
pip install -r requirements.txt
```

## Usage

Send a message through the speaker:

```
python send.py "hello world"
```

Listen on the microphone and print every message heard (Ctrl+C to stop;
`--level` shows a live mic level meter):

```
python receive.py --level
```

Test one laptop's speaker -> microphone path (plays and records at once):

```
python loopback.py "hello over the air" --save heard.wav
```

Pick devices by index or part of their name with `--device` (send/receive)
or `--input` / `--output` (loopback), e.g. `--output Realtek`. List them with
`python -m sounddevice`.

Every command takes `--baud` (sender and receiver must match) and the
receiving commands take `--guard` (see below).

Without audio hardware, use WAV files instead:

```
python send.py "hello world" --wav hello.wav
python receive.py --wav hello.wav
```

### If the microphone hears nothing

* Check the input level with `python receive.py --level` while talking.
* Windows: Settings > Privacy & security > Microphone must allow desktop apps.
* Turn off microphone "audio enhancements" / noise suppression for the
  device (Sound settings > the mic > Properties). Noise suppression treats
  steady tones as noise and removes them.
* Turn the speaker volume up, and keep the speaker and mic close together.
* Check which device Windows is playing to: a headset that just connected
  becomes the default output. Use `--output Realtek` (or your speaker's name).

## How it works

The receiver splits the audio into bit-long windows and uses the Goertzel
algorithm to measure the power at 1200 Hz and 2200 Hz in each window.
The louder tone decides the bit.

## Frame format

Each message is sent as one frame (`framing.py`):

| field    | size        | purpose |
|----------|-------------|---------|
| preamble | 32 bits     | `1010...` signal for the receiver to lock on to |
| sync     | 16 bits     | `0x2DD4`, marks exactly where the header starts |
| length   | 16 bits     | payload size in bytes (max 1024) |
| payload  | length × 8  | the message, UTF-8 |
| CRC-16   | 16 bits     | CRC-16/CCITT over length + payload; bad frames are dropped |

The receiver finds a frame by correlating the recording against the expected
preamble + sync waveform, so it doesn't need to know where the message starts.
The correlation works whatever the phase of the received signal, and a WAV
file can hold several frames.

## Room echo and speed

A room keeps echoing each tone for a few milliseconds after it stops. If a
bit is short, the echo of the previous bit is still loud when the next one
starts, and the receiver misreads it (inter-symbol interference). Two
defences:

* **Slower bits.** At 50 baud each bit lasts 20 ms instead of 10 ms.
* **Echo guard.** The receiver ignores the first 25% of every bit
  (`--guard 0.25`) and measures the tone only after the echo has faded.

Measured on one laptop (built-in speaker to built-in mic, audio enhancements
off), message "hello over the air" (224-bit frame):

| speed    | guard | bit errors per frame | frame decoded |
|----------|-------|----------------------|---------------|
| 100 baud | 0     | 4 – 22               | no            |
| 100 baud | 0.25  | 7 – 31               | no            |
| 50 baud  | 0     | 0 – 1                | 1 of 2        |
| 50 baud  | 0.25  | 0                    | yes, every run |
| 25 baud  | 0     | 0                    | yes            |

`channel.py` simulates a room (echo, a speaker/mic that's weaker at high
frequencies, low volume, noise) so this can be tested without playing sound.

## Tests

```
python -m unittest discover tests
```
