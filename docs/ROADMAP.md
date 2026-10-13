# Roadmap

## Done

- [x] Local, pinned three.js (works offline)
- [x] Modular frontend, readable backend, API and proxy tests
- [x] New 3D turntable: procedural vinyl, cueing tonearm, strobe, studio lighting
- [x] True VU meters with needle ballistics
- [x] Mobile camera framing
- [x] Demo mode (`VINYL_DEMO_AUDIO`) for development without a Pi
- [x] License (MIT)
- [x] Track recognition (AudD / ACRCloud / AcoustID) with automatic fallback, cover art as record label
- [x] Settings page with admin password
- [x] Pause and end-of-side detection (run-out groove click), mirrored by the 3D deck

## Next

- [ ] Verify recognition against real records on the Pi; tune the silence threshold
- [ ] Measure how often AcoustID matches on real records; drop it if it never does
- [ ] HTTPS (e.g. Caddy with a local CA) so system notifications work on phones
- [ ] Animate a record change in 3D when a new album is recognised
- [ ] Recently played list
- [ ] Optional vinyl crackle layer
- [ ] Production deployment: systemd unit, threaded WSGI server
- [ ] Screenshots / short video for the README
- [ ] Performance check on low-end phones (shadow map size, pixel ratio)
