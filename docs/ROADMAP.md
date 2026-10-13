# Roadmap

## Done

- [x] Local, pinned three.js (works offline)
- [x] Modular frontend, readable backend, API and proxy tests
- [x] New 3D turntable: procedural vinyl, cueing tonearm, strobe, studio lighting
- [x] True VU meters with needle ballistics
- [x] Mobile camera framing
- [x] Demo mode (`VINYL_DEMO_AUDIO`) for development without a Pi
- [x] License (MIT)
- [x] Track recognition (AudD / ACRCloud), gap detection, cover art as record label

## Next

- [ ] Verify recognition against real records on the Pi; tune the silence threshold
- [ ] AcoustID / Chromaprint as a free, open provider (works best from the start of a song)
- [ ] Animate a record change in 3D when a new album is recognised
- [ ] Recently played list
- [ ] Optional vinyl crackle layer
- [ ] Production deployment: systemd unit, threaded WSGI server
- [ ] Screenshots / short video for the README
- [ ] Performance check on low-end phones (shadow map size, pixel ratio)
