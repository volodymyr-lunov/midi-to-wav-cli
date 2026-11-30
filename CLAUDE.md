# midi-to-wav-converter

Shared tool, **public repo**: keep personal details out of committed files (`.claude/memory/` is git-ignored).

- `index.js`: `node index.js --files <a.mid> [b.mid …]` renders each MIDI with `fluidsynth`, then trims to the MIDI's length and loudness-normalises with `ffmpeg` (-14 LUFS). The soundfont path is hard-coded to the old Windows/WSL location (`soundfont` near the top of `index.js`), so rendering on this Linux machine needs that path updated first.
- `library/`: Python scripts that build the MIDI library youtube/IvoryHoursClassical draws from, under `$IVORY_LIBRARY/midi-library/`: `mutopia_fetch.py` (commercial-use licences only), then `build_catalog.py` (one `catalog.csv`). Usage is in each script's docstring. Run with `python3 -I`, after loading `IVORY_LIBRARY` from Ivory Hours' `tools/env.sh`.
