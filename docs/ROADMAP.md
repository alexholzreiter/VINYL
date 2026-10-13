# Roadmap

## Done

- [x] Local, pinned three.js (works offline)
- [x] Modular frontend, readable backend, API and proxy tests
- [x] New 3D turntable: procedural vinyl, cueing tonearm, strobe, studio lighting
- [x] True VU meters with needle ballistics
- [x] Mobile camera framing
- [x] Demo mode (`VINYL_DEMO_AUDIO`) for development without a Pi
- [x] License (MIT)

## Next

- [ ] Track recognition via audio fingerprinting
  - detect track changes from silence between songs in the stream
  - send a ~15 s snippet to a pluggable recognizer (AudD / ACRCloud, optional AcoustID)
  - API key in `.env`; feature is off without one, no audio leaves the Pi unless enabled
  - cover art from the Cover Art Archive becomes the 3D record label
  - show title, artist and album in "Jetzt läuft"
- [ ] Optional vinyl crackle layer
- [ ] Production deployment: systemd unit, threaded WSGI server
- [ ] Screenshots / short video for the README
- [ ] Performance check on low-end phones (shadow map size, pixel ratio)
