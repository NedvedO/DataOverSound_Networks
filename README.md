# Data over Sound

A small acoustic modem in Python. Text is sent from a speaker to a microphone
using binary FSK (frequency-shift keying): each bit is played as one of two tones.

| bit | tone |
|-----|------|
| 1   | 1200 Hz |
| 0   | 2200 Hz |

The default speed is 50 baud (50 bits per second). Settings are at the top of `modem.py`.

It is built as a small protocol stack, one file per layer:

| layer | file | job |
|-------|------|-----|
| application | `chat.py`, `transfer.py` | two-way chat; send/listen one message |
| transport | `reliable.py` | addresses, sequence numbers, ACKs, retransmission, fragmentation |
| link | `framing.py` | preamble + sync word, length, CRC-16; finds frames in a recording |
| physical | `modem.py`, `audio.py` | bits <-> tones (FSK); speaker and microphone |
| (testing) | `channel.py` | simulated room echo and lossy medium, no sound needed |
| (tools) | `loopback.py`, `visualize.py` | one-laptop test; plot a recording |

![Spectrogram of "hello world"](docs/spectrogram_clean.png)

## Setup

Python 3.10+ on Windows, macOS or Linux, with a speaker and a microphone.

```
pip install -r requirements.txt
```

`matplotlib` is only needed for `visualize.py`.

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

## Chat

Two people (or two terminals on one laptop) chat over sound:

```
python chat.py --addr 1 --peer 2 --name alice --peer-name bob     # person A
python chat.py --addr 2 --peer 1 --name bob --peer-name alice     # person B
```

Type a line and press Enter. Each message is sent reliably (see below) and
marked `[delivered in N s]` once the other side has acknowledged it. You can
keep typing while a message is on its way; lines are queued and sent in order.
Commands: `/stats` (protocol counters), `/verbose` (show every DATA/ACK),
`/quit`. `--log chat.txt` saves a transcript when you quit.

Example, Alice's terminal (one laptop, two terminals):

```
hi bob, this is alice                       <- typed by Alice
  ... sending
  [delivered in 9.9s] you: hi bob, this is alice
[20:20:21] bob: hey alice, got you loud and clear
```

Transcript saved with `--log`:

```
20:20:00  alice    delivered hi bob, this is alice
20:20:21  bob      received  hey alice, got you loud and clear
```

The link is half duplex (one shared "air"): if both people send at the same
moment the frames collide, neither is acknowledged, and both senders retry
after a slightly random timeout until one gets through.

## Reliable transfer (ACKs and retransmission)

`transfer.py` adds a transport layer on top of the frames (`reliable.py`):
stop-and-wait ARQ. Every DATA packet carries a sequence number; the receiver
answers with an ACK (also sent as sound). If the sender hears no ACK in time
it sends the packet again. If an ACK is lost, the receiver sees the same
sequence number twice, ACKs it again, and does not deliver the message twice.
Messages longer than 32 bytes are split into packets and reassembled.

```
python transfer.py listen --addr 2                    # terminal 1 (receiver)
python transfer.py send --addr 1 --to 2 "hello"        # terminal 2 (sender)
```

Both can run on the same laptop or on two machines. To see recovery from
loss, add `--drop-first 1` (lose exactly the first frame this node receives)
or `--loss 0.3` (lose 30% at random) to either side.

Packet layout (inside one frame's payload):

| field | size | purpose |
|-------|------|---------|
| type  | 1 B  | 1 = DATA, 2 = ACK |
| src   | 1 B  | sender's address; a node ignores its own echo |
| dst   | 1 B  | receiver's address |
| seq   | 1 B  | sequence number (starts at a random value) |
| flags | 1 B  | bit 0 = last packet of the message |
| data  | 0–32 B | DATA only |

Example run on one laptop with `--drop-first 1` on the sender (the first DATA
was also lost in the air, for real):

```
[   0.0s] -> DATA seq 177 (1/1, 13 B) send
[  10.2s]    timeout waiting for ACK 177
[  10.2s] -> DATA seq 177 (1/1, 13 B) RETRANSMIT #1
[  18.8s]    (pretending ACK seq 177 was lost)
[  20.5s]    timeout waiting for ACK 177
[  20.5s] -> DATA seq 177 (1/1, 13 B) RETRANSMIT #2
[  28.8s] <- ACK seq 177
[  28.9s] DELIVERED: all 1 packet(s) acknowledged in 28.8s
```

and on the receiver:

```
[  18.6s] <- DATA seq 177 from 1 (13 B)
*** message from node 1: lost ack demo
[  18.6s] -> ACK seq 177 to 1
[  28.6s] <- DATA seq 177 from 1 (duplicate, ACKing again)
[  28.6s] -> ACK seq 177 to 1
```

## Room echo and speed

A room keeps echoing each tone for a few milliseconds after it stops. If a
bit is short, the echo of the previous bit is still loud when the next one
starts, and the receiver misreads it (inter-symbol interference). Two
defences:

* **Slower bits.** At 50 baud each bit lasts 20 ms instead of 10 ms.
* **Echo guard.** The receiver ignores the first 25% of every bit
  (`--guard 0.25`) and measures the tone only after the echo has faded.

Measured on one laptop (built-in speaker to built-in mic, audio enhancements
off), message "hello over the air" (224-bit frame), in two sessions on the
same evening:

| session | speed    | guard       | bit errors per frame | frames decoded |
|---------|----------|-------------|----------------------|----------------|
| 1       | 100 baud | none / 0.25 | 4 – 31               | 0 of 4         |
| 1       | 50 baud  | none        | 0 – 1                | 5 of 6         |
| 1       | 50 baud  | 0.25        | 0                    | 4 of 4         |
| 1       | 25 baud  | none        | 0                    | 1 of 1         |
| 2       | 100 baud | 0.25        | 0                    | 5 of 5         |
| 2       | 50 baud  | 0.25        | 0                    | 5 of 5         |

The channel was noticeably better in the second session and 100 baud worked
too; the exact cause wasn't identified (possibly the enhancements setting
fully taking effect, or the room and volume). Because an acoustic channel
varies like this, the default stays at 50 baud with the echo guard, which
decoded every frame in both sessions. Try `--baud 100` if your setup is clean.

`channel.py` simulates a room (echo, a speaker/mic that's weaker at high
frequencies, low volume, noise) so this can be tested without playing sound.

## Seeing a transmission

`visualize.py` plots a WAV file: the waveform, a spectrogram (the two tones
appear as bright lines at 1200 and 2200 Hz), and the per-bit tone power the
receiver measured, with the frame fields marked. Record what the mic heard
with `loopback.py --save heard.wav`, then:

```
python visualize.py heard.wav                  # show it
python visualize.py heard.wav --out heard.png  # save it
```

## Tests

```
python -m unittest discover tests
```

The tests use generated audio, a simulated room (`channel.py`) and a
simulated lossy medium, so they need no speaker or microphone.
