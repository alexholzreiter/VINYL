# Third-party notices

| Component | Version | License | Where |
|---|---|---|---|
| [three.js](https://github.com/mrdoob/three.js) | 0.168.0 | MIT | vendored at `static/vendor/three/` (license text alongside) |
| [Flask](https://github.com/pallets/flask) | 3.x | BSD-3-Clause | Python dependency |
| [Requests](https://github.com/psf/requests) | 2.x | Apache-2.0 | Python dependency |
| [NumPy](https://numpy.org) | 1.x/2.x | BSD-3-Clause | Python dependency (song memory) |
| [python-zeroconf](https://github.com/python-zeroconf/python-zeroconf) | 0.x | LGPL-2.1 | Python dependency (Bonjour announcement), used unmodified |
| [FFmpeg](https://ffmpeg.org) | system package | LGPL/GPL | optional, invoked as an external program for track recognition; not bundled |
| [DarkIce](https://github.com/rafael2k/darkice) | system package | GPL-3.0 | separate program that streams the turntable to Icecast; installed by `docs/install.sh` from the system's package sources, not bundled |
| [Icecast](https://icecast.org) | system package | GPL-2.0 | separate streaming server; installed by `docs/install.sh` from the system's package sources, not bundled |

VINYL talks to DarkIce and Icecast only over the network (the audio stream); it contains no
code from them.

Optional online services (only when configured by the user): AudD, ACRCloud,
MusicBrainz and the Cover Art Archive. Their terms apply to that use.

## Inspiration

The visual quality bar was inspired by [thebuggeddev/vinyl](https://github.com/thebuggeddev/vinyl).
That repository has no license, so **no code, text, artwork or assets were copied**. The
turntable geometry, materials, procedural textures, label artwork and UI in this project
were written from scratch.
