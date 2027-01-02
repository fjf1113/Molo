# Molo Server

`molo_server.py` receives audio from the Molo iOS app, stores Opus chunks under `~/.molo/data/chunks/`, decodes Opus, splits sentences (Silero VAD), sends them to the local `asr` service, writes transcripts/telemetry to `~/.molo/data/molo.db` (while review/mirror state and in-app chat history use dedicated SQLite databases under `~/.molo/review/state/`), serves the iPhone app + `/v1/molo/*` APIs, and hosts the web dashboard at `/admin`.

## Run locally

```bash
MOLO_MODELS=~/.molo/models .venv/bin/python asr/server.py   # local ASR + speaker recognition, 127.0.0.1:4411
.venv/bin/python server/molo_server.py                      # Molo home server, 0.0.0.0:4450
```

## CLI utilities

```bash
.venv/bin/python server/molo_server.py doctor          # check models, libopus, asr, password
.venv/bin/python server/molo_server.py pair [URL]      # one-time molo://pair link + QR code
.venv/bin/python server/molo_server.py set-password    # set web dashboard password
```

## Configuration
All private settings and data live outside the repository under `~/.molo/` (`~/.molo/server.env`, `~/.molo/data/`).
