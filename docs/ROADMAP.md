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

## Idea: a shared song memory

Every VINYL learns the songs on its owner's records. If installations could share
what they learned, everyone would recognise more records for free.

- Opt-in upload of learned songs (fingerprints only, never audio) to a shared service
- Public API to identify a snippet against the shared library; VINYL asks it after its
  local memory and before the paid services
- Open questions before building:
  - **Metadata rights:** titles and albums come from AudD/ACRCloud, whose terms may not
    allow redistribution; key songs by MusicBrainz recording IDs (CC0) instead
  - **Trust:** wrong or malicious uploads; accept a song only after several installations
    agree, keep a reputation per installation, allow reports
  - **Format versioning:** fingerprints depend on the parameters in `memory.py`;
    the API needs a format version, and changes need re-learning or conversion
  - **Scale and cost:** SQLite is fine locally; a shared index needs a real server
    (Postgres or a dedicated inverted index), hosting, rate limits and API keys
  - **Privacy:** uploads reveal what someone listens to; anonymous installation IDs,
    no timestamps of plays
  - **Overlap with AcoustID:** an open database exists, but it needs whole songs from
    the start; our landmark prints match snippets from the middle. Check whether
    contributing there (or alongside) makes more sense than a new service
