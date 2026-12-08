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

## Tests

```
python -m unittest discover tests
```
