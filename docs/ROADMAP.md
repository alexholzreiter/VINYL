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
- [x] Camera tour with widescreen bars and song caption; fullscreen stage
- [x] Covers via Deezer / iTunes / MusicBrainz fallback; last track survives restarts
- [x] README with screenshots
- [x] Turn the record over in 3D after a side ends; auto-return turntables
- [x] Record collection with coverflow, play counts and favourite song
- [x] Cost: follow the record's track list (MusicBrainz) after one recognised song
- [x] Cost: song memory — records played before are recognised offline for free

## Next

- [ ] Verify recognition against real records on the Pi; tune the silence threshold
- [ ] Measure how often AcoustID matches on real records; drop it if it never does
- [ ] Song memory: verify track-list songs with it, and tune its thresholds on real records
- [ ] HTTPS (e.g. Caddy with a local CA) so system notifications work on phones
- [ ] Animate a record change in 3D when a new album is recognised
- [ ] Camera tour: cut to the next shot on a beat (level peaks)
- [ ] More detailed cartridge model for the stylus close-up
- [ ] Optional vinyl crackle layer
- [ ] Production deployment: systemd unit, threaded WSGI server
- [ ] Short video / GIF of the camera tour for the README
- [ ] Performance check on low-end phones (shadow map size, pixel ratio)
