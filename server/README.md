# Molo Server

`molo_server.py` receives audio from the Molo iOS app, decodes Opus, splits sentences (Silero VAD), sends them to the local `asr` service, stores everything in SQLite (`~/.molo/data/molo.db`), serves the iPhone app + `/v1/molo/*` review APIs, and hosts the web dashboard at `/admin`.

## Run locally

```bash
.venv/bin/python asr/server.py            # local ASR + speaker recognition, 127.0.0.1:4411
.venv/bin/python server/molo_server.py    # Molo home server, 0.0.0.0:4450
```

## CLI utilities

```bash
.venv/bin/python server/molo_server.py doctor          # check models, libopus, asr, password
.venv/bin/python server/molo_server.py pair [URL]      # one-time molo://pair link + QR code
.venv/bin/python server/molo_server.py set-password    # set web dashboard password
```

## Configuration
All private settings and data live outside the repository under `~/.molo/` (`~/.molo/server.env`, `~/.molo/data/`).
