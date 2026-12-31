# Music Service

A self-hosted bass practice library and read-only public tab collection. Upload private MP3/WAV tracks, edit songs and tablature, play along with a synchronized visual score, and optionally publish a snapshot of a tab. Originally built for recording clips from an Icecast turntable stream; existing song and clip data remain compatible.

## Architecture

- **Private FastAPI app** (8080): authenticated browser interface, REST API, uploads/playback, tab editor, vinyl recording, publish/unpublish.
- **Public FastAPI renderer** (8081): read-only, server-rendered HTML for /music/ and /music/{song_id}/. Receives only a JSON snapshot of explicitly published tabs; it does not mount the database or audio volume and has no CRUD or playback endpoints.
- **SQLite + audio files**: persistent volume, single replica, scheduled on the designated database node. The publication snapshot is recreated from SQLite on restart.
- **Docker / GHCR / k3s**: CI tests and publishes the application image; manifests configure the deployment and separate internal services.

Keep private data out of Git and container images. Both Kubernetes Services are ClusterIP; publish only the public renderer. A public source repository does not disclose your saved songs, files, password, or unpublished tabs.

## Local development

Requires Python 3.12+, uv, and Node.js for the timing tests. Install FFmpeg for vinyl recording.

    uv sync --locked
    uv run --locked python -m unittest discover -s tests -v
    npm test

Run the private UI (defaults to localhost only):

    MUSIC_ADMIN_PASSWORD='local-development-only' uv run --locked uvicorn music_service.main:app --port 8080

Open http://127.0.0.1:8080; username is admin, password is the development value. Do not reuse the development password for deployment.

In a second terminal:

    uv run --locked uvicorn music_service.public:app --port 8081

Open http://127.0.0.1:8081/music/ to see only published tabs.

## Practice workflow

1. Add a song with title and artist, then optionally upload your private MP3/WAV (up to 100 MiB).
2. Choose 4, 5 or 6 strings, set tuning, tempo, beats per bar, subdivision and the audio start offset.
3. Click a string/subdivision and enter a fret (0–24 or x). Use arrow keys, Enter, Delete, the fret palette and the note-length selector. Navigate or add bars, and undo edits.
4. Save the score. Play the uploaded song with a following playhead, or select **Bass tabs** for a locally synthesized bass guide. Change speed, seek by clicking a beat, or loop the selected bar. No external API or audio sample is used.
5. The public tab is optional. Only publish if you have permission to publish it. The public renderer receives static text, never private audio or score editing controls. Existing publications change only when explicitly republished.

Scores use a fixed-tempo grid with a configurable offset, rather than automatically detecting rhythm or transcribing audio. For existing ASCII tabs, open **Import or edit plain text tab**, choose matching tuning, then import aligned fret/dash notation. Import maps character positions to subdivisions (review the timing before saving). Legacy timestamped ASCII tabs still work in the plain-text preview.

Vinyl capture remains available for short, private clips. Existing databases migrate automatically on application startup; the new score table is additive.

## API

The authenticated Swagger UI is at /docs.

| Endpoint | Methods |
| --- | --- |
| /api/songs | GET, POST |
| /api/songs/{song_id} | GET, PUT, DELETE |
| /api/songs/{song_id}/track | GET, PUT (multipart field file), DELETE |
| /api/songs/{song_id}/track/audio | GET (supports byte ranges) |
| /api/songs/{song_id}/recordings | GET, POST |
| /api/recordings/{recording_id}/audio | GET |
| /api/recordings/{recording_id} | DELETE |
| /api/songs/{song_id}/publication | GET, PUT, DELETE |

Create/update a song using title, artist and bass_tab. To publish, send {"rights_confirmed": true}. All endpoints above require private credentials in the deployed service.

## Deployment

See [DEPLOYMENT.md](DEPLOYMENT.md) for repo creation, GHCR, database migration, Kubernetes, and public website routing.

## Security and data handling

- No audio file, recording, personal data or credential belongs in the source repository.
- The admin service fails closed when its password is missing. It uses HTTP Basic authentication: use a local SSH tunnel or HTTPS and an identity-aware access gateway. Never expose the admin service over unencrypted public HTTP.
- The read-only renderer does not have a database volume, an audio volume, or admin credentials. Published text is HTML-escaped. It can only read the explicit publication snapshot.
- Private uploads are checked for allowed extensions and matching audio headers, saved under generated names, and size-limited. They are never executed. Use properly encoded files from lawful sources.
- The project does not provide any copyrighted songs or song transcriptions. Publication requires an explicit rights confirmation. Keep any tab private when permission to publish it is uncertain.
- A public repository is a source-code showcase, not a publication of your media library. Make backups of your persistent data; node-local storage is not a backup.

## Automatic recording

Set `AUTOMATIC_RECORDING=true` on the private service to monitor the configured capture URL and automatically start a session after two seconds above -45 dBFS, stopping after twenty seconds below it. Configure `RECORDING_START_THRESHOLD_DB`, `RECORDING_START_DELAY_SECONDS` and `RECORDING_STOP_DELAY_SECONDS` to tune detection. Disabled by default. Manual sessions take precedence while active. Automatic sessions use the existing FLAC storage and sample API. The recorder decodes one source connection to stereo 44.1 kHz PCM and passes the same audio to the FLAC encoder, with the detection window retained as pre-roll. A stalled stream is reconnected automatically. The capture is resampled to 44.1 kHz and FLAC cannot restore quality lost by an MP3 source.
