# Living-room digital twin

A simulated audience watches a movie. Their reactions go through the same path as in the product: camera and microphone, the PC, compression, the network or the device, the queue and the models, and the production `ServerSession` rules. The events that come back are scored against what the audience actually did, which the twin knows exactly because it decided it.

**Open [`index.html`](index.html) in any browser** (offline, no install). Press **Guided tour** for the explained version, or choose a system and press Play. `server/tools/twin_video.py` records the guided tour as an MP4.

## The guided tour

The tour follows one laugh in chapters. Each chapter pauses, zooms to one part of the screen, dims the rest, and explains it in a caption, with a **Built by our team** card for what we implemented there:

| Chapter | Zooms to | Built by our team |
|---|---|---|
| Hook | the real audience recording (or its placeholder) | |
| 1 · The room | camera, microphone, face scores | a face never opens a clip alone |
| 2 · On the PC | ring buffer, analysis copy, compression | WebP + Opus: −97.9% upload |
| 3 · To the cloud | SSM, K3s pods, Redis Streams, GPU, RDS | no inbound ports, Secrets Manager, metadata-only RDS |
| 4 · The decision | the rules: sound alone or sound + face | fine-tuning: recall 35% → 76% |
| 5 · The clip | timeline: event back, clip from 15 s before | ring buffer + pre-roll keep the cause |
| Full speed, 6 · V2, stress tests | whole screen, then the data path | 0 bytes on the device; why V2 exists |
| Real recording | your recording through the real models | |
| Results, outro | the many-session table | |

The chapters, captions and narration are the `STORY` list in [`viewer.html`](viewer.html). Each chapter lasts at least as long as its narration at about 2.6 words per second.

## Add the real recording

```bash
python3 server/tools/twin_footage.py --video recording.mp4 \
    --models models-device --face-python .venv-face/bin/python \
    [--labels labels.csv] [--content what-was-on-tv.mp4] [--start 12 --duration 90] [--tour-from 30]
python3 server/tools/twin_run.py trace           # adds docs/twin/footage.json as one more system
python3 server/tools/twin_video.py --out encore-twin.mp4
```

The recording is scored by the real V2 models (YAMNet head, MediaPipe head) and decided by `ServerSession`, chunk by chunk as the PC sends it. It then plays in the room panel, opens the tour (hook) and has its own chapter. `labels.csv` (`onset_s,end_s,kind[,stimulus_s]`, times in the recording) is optional: with it the viewer also scores moments caught and whether each clip shows its cause. `--stand-in loudness` checks the plumbing without the models. The recording and `footage.json` stay out of git (`.gitignore`).

## Narration and subtitles

```bash
python3 server/tools/twin_narrate.py encore-twin.mp4                  # on a Mac: the say voice → encore-twin-voice.mp4
python3 server/tools/twin_narrate.py encore-twin.mp4 --recorded voice/  # your own takes 01.m4a, 02.m4a, …
python3 server/tools/twin_narrate.py encore-twin.mp4 --subtitles-only   # encore-twin.srt for YouTube
```

`encore-twin.narration.txt` lists every line with its start time and length, as a script to read.

| On screen | What it shows |
|---|---|
| The room | Viewers react to stimuli in the movie with a delay. The camera reads every face; the server gets the largest one. |
| How one reaction travels | Each 0.5 s chunk: the PC's ring buffer and analysis copy, compression (4.54 MB → 97 KB per 12 s), the SSM tunnel or loopback, the K3s pods (`encore-server`, Redis Streams, `encore-inference`) or the on-device models, EM-11 rules, RDS. Packets pile up where the system is too slow. |
| Server rules | The sound and face scores the server has seen, against each reaction's levels, and the 5 s sound + face evidence. |
| Timeline | Stimuli, each viewer's reactions, the sound score, events with their delay to the PC, and the clip windows: green when the clip shows the cause, orange when the start was already overwritten, grey for false clips, red for missed moments. |

## Results (synthetic)

`python3 server/tools/twin_run.py stats` · 30 sessions of 10 minutes per system · 95% intervals · [`stats.json`](stats.json)

| System | Moments caught | Clip shows the cause | False clips per hour | Typical delay |
|---|---|---|---|---|
| V1 · AWS GPU · home Wi-Fi | 96% [93–98] | 100% [99–100] | 30.2 [25.6–35.4] | 0.8 s |
| V1 · weak uplink (48 kbps) | 89% [85–92] | **15% [11–20]** | 22.2 [18.3–26.7] | **80 s** |
| V2 · laptop CPU | 94% [90–96] | 100% [99–100] | 31.6 [26.9–36.9] | 0.8 s |
| V2 · TV-class Arm CPU | 94% [90–96] | 100% [99–100] | 31.6 [26.9–36.9] | 0.8 s |
| V1's models on a TV CPU | 93% [90–96] | **32% [26–38]** | 28.8 [24.3–33.9] | **32 s** |

What the twin says, under its assumptions:

- **The face helps recall and costs false clips.** On the same sessions, sound alone catches 83% (V1) and 77% (V2) of moments with 6.6 false clips per hour; adding the face catches 96% and 94% (exact McNemar p < .001 for both) but opens about 30 false clips per hour. The face levels were set on single images (18% and 10% false opens per image); over 5 s of frames those add up. The twin is where to tune them before a real audience.
- **The uplink must exceed 64.7 kbps.** Below it, chunks queue on the PC, results arrive more than a minute late, and the 35 s ring buffer has already dropped the clip's start.
- **V1's models cannot run on a TV.** At 564 ms per 0.5 s chunk the work piles up. V2 at an assumed 4× slowdown still uses a fifth of the budget.
- **15 s of pre-roll is generous** for the assumed reaction delay (median 0.7 s): 5 s already shows the cause every time. Measure real delays before shortening it.

## What is real and what is assumed

| Part | Source |
|---|---|
| Rules, fusion, refires, events | The production `ServerSession` (`server/encore_server/`), unchanged |
| Clip windows | The contract's R10 rule (`contracts/reference/encore_contract.py`); a test checks they agree |
| Model scores | Synthetic, calibrated: each reaction reaches its sound level with the held-out recall in the README; faces pass their level as often as the face study measured; everyday sounds open about 7.6 events per hour with sound alone, as in EM-11 |
| Bytes per chunk, inference times on the GPU and laptop | Measured (README) |
| Audience behaviour, uplink and RTT, TV slowdown, MediaPipe time | Assumed, listed in `server/tools/twin/scenario.py` and `system.py` |

**This is not a measurement of a real audience.** Calibrate it with real recordings (the presentation dry run) and report both side by side.

## Run

```bash
python3 server/tools/twin_run.py stats --sessions 30   # docs/twin/stats.json (about 12 min)
python3 server/tools/twin_run.py trace --seed 10       # docs/twin/index.html from viewer.html
python3 server/tools/twin_video.py --out encore-twin.mp4   # guided tour; --plan presets for the plain run (Playwright, Chrome, ffmpeg)
python3 -m pytest server/tests/test_twin.py
```
