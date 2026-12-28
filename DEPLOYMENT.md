# Deploy on k3s

The original Music Service ran under systemd on the record-player host. This release keeps the same song/recording schema and adds tracks and publications. Do not delete the old service or its data until the new deployment and backup have been verified.

## 1. Publish the source repository

On the development laptop, extract the ZIP into ~/projects and enter the extracted directory music-service:

    cd ~/projects/music-service
    git init -b main
    git add .
    git status --short
    git commit -m "Initial Kubernetes music service"
    gh repo create music-service --public --source=. --remote=origin --push

This project already contains pyproject.toml and uv.lock; do not run uv init.

For a private repo, replace --public with --private. No license is assigned by this bundle; choose a license yourself if you want to grant reuse rights. Review the staged filenames before pushing. There should be no audio, database, backups, secrets, or local configuration.

The Actions workflow tests and builds ghcr.io/hectorauvinen/music-service:latest. If your repository name/owner differs, update the two image references in k8s/deployment.yaml.

    gh run watch

Once the image has been published, set its GHCR package visibility to public if acceptable (the image contains code and dependencies, not your personal data). GitHub package visibility is separate from repository visibility. Otherwise configure a GHCR pull secret for the cluster and add imagePullSecrets to the pod template.

## 2. Verify the database node

On the k3s control-plane machine:

    sudo k3s kubectl get nodes -o wide
    sudo k3s kubectl get storageclass local-path
    sudo k3s kubectl get node db-node -o jsonpath='{.metadata.labels.kubernetes\.io/hostname}'

The manifest explicitly uses the label kubernetes.io/hostname: db-node. If your node has a different hostname label, change it in both the Deployment and migration Pod. Do not remove the nodeSelector just to make a pending Pod start elsewhere.

The PVC requests 10Gi of local-path storage. It binds to the node selected for the first consumer. Verify available disk space; local-path capacity requests are not a guarantee of available disk space or an enforced quota. A single replica and Recreate strategy avoid concurrent writers to SQLite.

Clone the public repository onto the control plane (or securely copy the project files if private):

    git clone https://github.com/HectorAuvinen/music-service.git
    cd music-service
    sudo k3s kubectl apply -f k8s/storage.yaml

## 3. Bring over the existing data (recommended)

The systemd service's database is /var/lib/music-service/music.sqlite3. It includes the existing song metadata, bass tabs and captured clips. This migration uses the SQLite online backup API rather than copying the live WAL database.

On your development laptop, inside the extracted project:

    scp scripts/backup_sqlite.py bean@bean:~/backup_music.py
    ssh bean@bean

On the vinyl host (bean):

    sudo python3 ~/backup_music.py /var/lib/music-service/music.sqlite3 ~/music-backup.sqlite3
    sudo chown bean:bean ~/music-backup.sqlite3
    exit

Back on the development laptop:

    scp bean@bean:~/music-backup.sqlite3 ~/music-backup.sqlite3
    scp ~/music-backup.sqlite3 homeserver:~/music-backup.sqlite3

Do not move this backup inside either Git repository. The backup script refuses to overwrite an existing backup; choose a new destination if one already exists.

Back on the control plane, inside the cloned service repo:

    sudo k3s kubectl apply -f k8s/maintenance/import-pod.yaml
    sudo k3s kubectl wait --for=condition=Ready pod/music-import --timeout=120s
    sudo k3s kubectl get pod music-import -o wide
    sudo k3s kubectl exec music-import -- test ! -e /data/music.sqlite3 &&
      sudo k3s kubectl cp --no-preserve ~/music-backup.sqlite3 music-import:/data/music.sqlite3
    sudo k3s kubectl exec music-import -- ls -l /data/music.sqlite3
    sudo k3s kubectl delete pod music-import

The condition prevents overwriting an existing database; if it fails, stop and investigate rather than forcing the copy. Never copy a SQLite database over a running deployment. Keep the original and the backup until you have verified migration, and don't make changes in the old UI during cutover.

Skip this section only if you deliberately want an empty library.

## 4. Set configuration and deploy

On the control-plane machine, in a Bash shell, create a private admin password without putting the value in your repository or shell command history:

    read -rsp 'Choose a strong Music admin password: ' MUSIC_PASSWORD; echo
    printf '%s' "$MUSIC_PASSWORD" | sudo k3s kubectl create secret generic music-service-auth \
      --from-literal=username=admin --from-file=password=/dev/stdin
    unset MUSIC_PASSWORD

Use the current LAN address of the record-player host. The address is external to Kubernetes; port 8000 must be reachable from db-node for vinyl capture. Replace the placeholder before running:

    sudo k3s kubectl create configmap music-service-config \
      --from-literal=icecast-url=http://VINYL_HOST_LAN_IP:8000/live.mp3

Then:

    sudo k3s kubectl apply -f k8s/deployment.yaml
    sudo k3s kubectl rollout status deployment/music-service --timeout=180s
    sudo k3s kubectl get pods -l app=music-service -o wide
    sudo k3s kubectl get pvc music-service-data
    sudo k3s kubectl get svc music-service music-public

Verify that the Pod is on db-node, has two ready containers, and its PVC is Bound. If it is pending or ImagePullBackOff, use kubectl describe pod and resolve node/storage or GHCR permissions.

## 5. Use the private library

On your development laptop:

    ssh -t -L 18080:127.0.0.1:18080 homeserver \
      'sudo k3s kubectl port-forward svc/music-service 18080:8080'

Keep the terminal open. Browse http://127.0.0.1:18080 and sign in as admin with your chosen password. The API docs are at http://127.0.0.1:18080/docs.

For remote use, the alternative is a dedicated HTTPS hostname protected by Cloudflare Access (configure Access before exposing the hostname), with application authentication still enabled. Do not route the private service to an unrestricted public hostname.

## 6. Expose read-only tabs on the website

Verify the public renderer locally first, in a separate laptop terminal:

    ssh -t -L 18081:127.0.0.1:18081 homeserver \
      'sudo k3s kubectl port-forward svc/music-public 18081:8081'

Visit http://127.0.0.1:18081/music/. Until you explicitly publish a tab, the list should be empty. Confirm that /api/songs, /docs and /api/recordings/1/audio return 404 on port 18081.

Your Cloudflare Tunnel / reverse proxy should route requests for the main website's /music path to the public renderer, before the catch-all website route. For a cloudflared locally managed ingress configuration, add this entry above the website's general hostname rule:

    - hostname: hectorauvinen.com
      path: ^/music(/|$)
      service: http://music-public.default.svc.cluster.local:8081

Keep the existing website route and all other routes unchanged. Match this configuration to your actual tunnel (a remotely managed tunnel uses the equivalent public hostname/path configuration; a tunnel that targets an nginx reverse proxy may instead route /music/ within that proxy). Preserve the full /music path; don't strip the prefix.

Do not expose music-service:8080 through this public rule. The public renderer has no admin/track endpoints. Enable a cache bypass for /music* if you use a custom Cloudflare cache rule; this protects availability of publication updates and unpublishing.

Once https://hectorauvinen.com/music/ works, add a Music nav link to the Astro website or merge the prepared nav change. Changes published in the admin UI now appear without rebuilding Astro.

## 7. Finish the migration

Check old songs, old recordings, add and play a test audio file, add timing markers, and publish an original tab. Confirm removal and public privacy. Keep the old SQLite backup.

Only when you are satisfied, on bean:

    sudo systemctl disable --now music-service

This does not stop icecast2 or vinyl-radio. Leave the old database in place until you're comfortable with the new service.

## Updates

After updating the repository, pushing to main and waiting for CI/GHCR:

    sudo k3s kubectl rollout restart deployment/music-service
    sudo k3s kubectl rollout status deployment/music-service

For future releases, use specific image tags/digests when you need deterministic rollback. Back up /data before changes to the database schema.

## Audio sessions

The private Swagger UI exposes POST /api/audio/sessions to start recording with title and artist, POST /api/audio/sessions/stop to finish, GET /api/audio/sessions to list, GET /api/audio/sessions/{session_id}/audio to download FLAC, and POST /api/audio/sessions/{session_id}/samples to export WAV using start and duration in seconds. Masters and samples reside on the existing PVC under /data/sessions. One capture at a time, maximum four hours. Check disk space before recording. FLAC preserves the decoded input; MP3 input is not lossless. The optional capture-url ConfigMap key selects a separate HTTP lossless source without changing the existing practice recorder. After connecting the USB turntable to the Ubuntu capture host, inspect its supported ALSA formats with arecord -l and arecord --dump-hw-params using the selected device. Configure a compatible lossless HTTP source before setting capture-url and restarting the deployment. Never expose the private API publicly.

Open `/recordings` in the private UI to view all sessions (including automatic captures), edit title, artist, album and side, and download completed FLAC files. Metadata changes preserve the session ID and audio. The private API also supports GET and PUT `/api/audio/sessions/{session_id}`; PUT accepts `title`, `artist`, `album` and `side`.
