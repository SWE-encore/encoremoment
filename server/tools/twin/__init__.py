"""Living-room digital twin: simulated viewing sessions with known reactions, replayed through the real server.

A twin session is a content timeline with moments meant to provoke a reaction (stimuli) and a small audience whose
reactions are drawn from stated distributions. Because the twin decides who reacts, when and how strongly, the ground
truth is known exactly. The session is rendered to the packets a PC sends (0.5 s audio chunks, each with one
320x180 camera frame) and fed to the production ``ServerSession``; the events that come back are scored against the
ground truth.

    scenario.py  the timeline and the audience (seeded, reproducible)
    room.py      the microphone signal: reactions through a room, the content's residual echo, noise
    camera.py    the camera frames: scripted face scores, or face photos composed onto a frame (optionally WebP)
    replay.py    packets through ServerSession, events and clip windows back
    metrics.py   moments found, false clips per hour, delay, whether the clip shows the cause
    stats.py     Wilson, exact Poisson, session bootstrap, exact McNemar, Spearman

Run it with ``server/tools/twin_run.py``. Results from the twin are synthetic: report them as such, next to real
recordings wherever those exist.
"""
