# Data over Sound

A small acoustic modem in Python. Text is sent from a speaker to a microphone
using binary FSK (frequency-shift keying): each bit is played as one of two tones.

| bit | tone |
|-----|------|
| 1   | 1200 Hz |
| 0   | 2200 Hz |

The default speed is 100 baud (100 bits per second). Settings are at the top of `modem.py`.

## Setup

```
pip install -r requirements.txt
```

## Usage

Encode a message to a WAV file:

```
python send.py "hello world" --wav hello.wav
```

Decode it back to text:

```
python receive.py --wav hello.wav
```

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

## Tests

```
python -m unittest discover tests
```
