# Music Service

A self-hosted bass practice library and read-only public tab collection. Upload private MP3/WAV tracks, edit songs and tablature, follow timestamped sections during playback, and optionally publish a snapshot of a tab. Originally built for recording clips from an Icecast turntable stream; existing song and clip data remain compatible.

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

1. Add a song with title and artist.
2. Upload an MP3 or WAV (up to 100 MiB) and enter your bass tab.
3. Save the song. Untimed ASCII tablature is supported.
4. Insert time markers on their own lines to synchronize sections. While the audio plays, use **Insert current time** to create markers. Click a timestamp to seek; adjust playback speed as needed.
5. The public tab is optional. Only click **Publish saved tab** if you have the right to publish it. Editing a song doesn't automatically change the published snapshot. Publish saved changes explicitly or unpublish it.

Example (an original exercise, not a transcription):

    [00:00.000]
    G|--------|
    D|--------|
    A|--2-----|
    E|--------|

    [00:08.500]
    G|--------|
    D|--------|
    A|--------|
    E|--3-----|

The player highlights the latest timestamped block. Timing is entered manually; the service doesn't attempt to infer bass notes or beat alignment automatically. Vinyl capture remains available for short, private clips.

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
