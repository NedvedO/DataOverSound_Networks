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

## Tests

```
python -m unittest discover tests
```
