#!/usr/bin/env bash
# Real portable backup/restore test using two randomly-named disposable projects.
set -euo pipefail
cd -- "$(dirname -- "${BASH_SOURCE[0]}")/../.."
python=${PYTHON:-python3}
"$python" -c 'import httpx, PIL'
qa=$(mktemp -d "${TMPDIR:-/tmp}/messenger-backup-qa.XXXXXXXX")
export QA_PATH="$qa"
origin="messenger-backup-qa-$(openssl rand -hex 8)"
restored="${origin}-restored"
origin_compose="$PWD/deploy/selfhost/compose.yml"
restored_compose="$PWD/deploy/selfhost/compose.yml"
origin_install="$PWD/install.sh"
legacy_major=0
rich_current=0
compose_file() {
    if [[ "$1" == "$origin" ]]; then printf '%s\n' "$origin_compose"; else printf '%s\n' "$restored_compose"; fi
}
port() { "$python" -c 'import socket;s=socket.socket();s.bind(("127.0.0.1",0));print(s.getsockname()[1])'; }
export ORIGIN_PORT=$(port)
export RESTORED_PORT=$(port)
[[ "$ORIGIN_PORT" != "$RESTORED_PORT" ]]
unset POSTGRES_PASSWORD JWT_SECRET CRYPTO_KEY ADMIN_USERNAME COOKIE_SECURE MESSAGE_WRITE_LIMIT_PER_MINUTE OUTGOING_WEBHOOK_ALLOWED_HOSTS TOTP_ENROLLMENT_ENABLED RICH_V1_WRITE_ENABLED
export ADMIN_PASSWORD=$(openssl rand -hex 16)
export MESSENGER_BIND=127.0.0.1
cleanup() {
    local failed=0
    [[ "$origin" =~ ^messenger-backup-qa-[a-f0-9]{16}$ && "$restored" == "$origin-restored" ]] || return 1
    for project in "$origin" "$restored"; do
        if [[ -f "$qa/$project.env" ]]; then
            MESSENGER_PROJECT="$project" docker compose --project-name "$project" --env-file "$qa/$project.env" -f "$(compose_file "$project")" down -v --remove-orphans || failed=1
        fi
        docker image rm "$project-api:local" "$project-web:local" >/dev/null 2>&1 || true
        for role in api web; do
            while IFS= read -r tag; do
                [[ -z "$tag" ]] || docker image rm "$tag" >/dev/null 2>&1 || true
            done < <(docker image ls --filter "reference=$project-$role:pre-update-*" --format '{{.Repository}}:{{.Tag}}')
        done
    done
    if (( failed )); then
        printf 'Cleanup failed; isolated projects %s and %s; %s\n' "$origin" "$restored" "$qa" >&2
        return 1
    fi
    rm -rf -- "$qa"
}
trap cleanup EXIT
export MESSENGER_PROJECT="$origin" MESSENGER_ENV_FILE="$qa/$origin.env" MESSENGER_PORT="$ORIGIN_PORT"
# Opt-in previous-release runtime upgrade. Archive tracked code only; both
# old and new releases share the same randomly named disposable project.
if [[ -n "${QA_PREVIOUS_REF:-}" ]]; then
    previous=$(git rev-parse --verify "${QA_PREVIOUS_REF}^{commit}")
    mkdir "$qa/previous"
    git archive "$previous" | tar -xf - -C "$qa/previous"
    [[ -f "$qa/previous/install.sh" && ! -e "$qa/previous/.env" && ! -e "$qa/previous/.env.selfhost" ]]
    origin_compose="$qa/previous/deploy/selfhost/compose.yml"
    origin_install="$qa/previous/install.sh"
    if grep -Fq ':/var/lib/postgresql/data' "$origin_compose"; then legacy_major=1; fi
    bash "$origin_install"
    printf 'PASS: previous tracked runtime installed (%s)\n' "${previous:0:12}"
else
    bash install.sh
    rich_current=1
    # Protect synthetic fixture files, without changing previous archive modes.
    umask 077
    export QA_RICH_ORIGIN="$origin" QA_RICH_RESTORED="$restored" QA_RICH_NONCE=$(openssl rand -hex 32)
    printf '%s\n' "$QA_RICH_NONCE" > "$qa/.rich-ops-marker"
    "$python" tests/ops/rich_backup_restore_probe.py default
    # Only the randomly-named disposable origin enables new rich writes and
    # synthetic non-owner TOTP enrollment. Never inherit either flag.
    sed -i 's/^RICH_V1_WRITE_ENABLED=false$/RICH_V1_WRITE_ENABLED=true/;s/^TOTP_ENROLLMENT_ENABLED=false$/TOTP_ENROLLMENT_ENABLED=true/' "$qa/$origin.env"
    grep -Fxq 'RICH_V1_WRITE_ENABLED=true' "$qa/$origin.env"
    grep -Fxq 'TOTP_ENROLLMENT_ENABLED=true' "$qa/$origin.env"
    MESSENGER_PROJECT="$origin" docker compose --project-name "$origin" --env-file "$qa/$origin.env" -f "$origin_compose" \
        up -d --wait --no-build --pull never --force-recreate app web
fi
"$python" - <<'PY'
import io
import json
import os
from pathlib import Path
import hashlib

import httpx
from PIL import Image

with httpx.Client(base_url='http://127.0.0.1:'+os.environ['ORIGIN_PORT']+'/api/v1', timeout=10) as client:
    token = client.post('/auth/login', json={'username':'admin','password':os.environ['ADMIN_PASSWORD']}).raise_for_status().json()['access_token']
    client.headers['Authorization'] = 'Bearer '+token
    client.patch('/users/me',json={'username':'admin','status':'Restored status'}).raise_for_status()
    client.patch('/admin/media-settings',json={'quality':77}).raise_for_status()
    client.patch('/admin/storage-policy',json={'max_upload_mb':7}).raise_for_status()
    invite = client.post('/auth/invite').raise_for_status().json()['code']
    peer_name, peer_password = 'restore-peer', 'restore-peer-test-1234'
    peer_token = client.post('/auth/register',json={'username':peer_name,'password':peer_password,'invite_code':invite}).raise_for_status().json()['access_token']
    peer_headers = {'Authorization':'Bearer '+peer_token}
    peer_id = client.get('/users/me',headers=peer_headers).raise_for_status().json()['id']
    dnd_until=client.patch('/users/me/dnd',headers=peer_headers,json={'minutes':480}).raise_for_status().json()['dnd_until']
    dnd_schedule={'start_minute':1320,'end_minute':480,'timezone':'Europe/Amsterdam'}
    assert client.patch('/users/me/dnd/schedule',headers=peer_headers,json={'schedule':dnd_schedule}).raise_for_status().json()['dnd_schedule']==dnd_schedule
    recovery_codes = client.post('/auth/recovery-codes',headers=peer_headers,json={'password':peer_password}).raise_for_status().json()['codes']
    recovery_code, expired_code = recovery_codes[:2]
    bot = client.post('/admin/bots',json={'username':'restore-bot'}).raise_for_status().json()
    bot_id = bot['id']
    chat = client.post('/chats/group',json={'name':'Restore test','member_ids':[peer_id,bot_id]}).raise_for_status().json()['id']
    broadcast=client.post(f'/chats/{chat}/messages',json={'content':'@channel restore broadcast'}).raise_for_status().json()
    assert broadcast['group_mention']=='channel'
    bot_path = f'/admin/bots/{bot_id}'
    bot_token = client.post(bot_path+'/tokens',json={'name':'Backup bot','scopes':['chats:read','messages:write']}).raise_for_status().json()['token']
    hook_token = client.post(bot_path+'/webhooks',json={'name':'Backup incoming','chat_id':chat}).raise_for_status().json()['token']
    image = io.BytesIO()
    Image.new('RGB',(16,16),(50,100,150)).save(image,format='JPEG')
    media = client.post('/media/upload', files={'file':('test.jpg',image.getvalue(),'image/jpeg')}).raise_for_status().json()
    duplicate = client.post('/media/upload', files={'file':('duplicate.jpg',image.getvalue(),'image/jpeg')}).raise_for_status().json()
    assert media['id'] != duplicate['id'] and media['url'] != duplicate['url']
    message = client.post(f'/chats/{chat}/messages',json={'content':'Encrypted restore fixture','media_id':media['id']}).raise_for_status().json()
    actual = client.get(media['url']).raise_for_status().content
    attachment=client.post('/media/files',files={'file':('restore.txt',b'private restore attachment','text/plain')}).raise_for_status().json()
    video_bytes=Path('tests/fixtures/inline-video.mp4').read_bytes()
    video=client.post('/media/files',files={'file':('restore.mp4',video_bytes,'video/mp4')}).raise_for_status().json()
    poster=video['url'].replace('/media/','/media/poster/',1)
    assert client.post(poster,files={'file':('poster.jpg',image.getvalue(),'image/jpeg')}).status_code==204
    poster_sha=hashlib.sha256(client.get(poster).raise_for_status().content).hexdigest()
    client.post(f'/chats/{chat}/messages',json={'content':'Video poster restore','media_id':video['id'],'thread_root_id':message['id']}).raise_for_status()
    thread=client.post(f'/chats/{chat}/messages',json={'content':f'Follow up @{peer_name}','media_id':attachment['id'],'thread_root_id':message['id']}).raise_for_status().json()
    image.seek(0)
    sticker=client.post('/emojis/',headers=peer_headers,data={'shortcode':'restore_sticker'},files={'file':('sticker.jpg',image.getvalue(),'image/jpeg')}).raise_for_status().json()
    Path(os.environ['QA_PATH'],'fixture.json').write_text(json.dumps({'token':token,'chat':chat,'id':message['id'],'broadcast':broadcast['id'],'url':media['url'],'media_id':media['id'],'duplicate':duplicate['url'],'duplicate_id':duplicate['id'],'legacy':'/media/2025/01/01/11111111111111111111111111111111.bin','sha':hashlib.sha256(actual).hexdigest(),'raw_sha':hashlib.sha256(image.getvalue()).hexdigest(),'raw_size':len(image.getvalue()),'peer_token':peer_token,'peer_name':peer_name,'peer_password':peer_password,'dnd_until':dnd_until,'dnd_schedule':dnd_schedule,'thread':thread['id'],'file':attachment['url'],'video':video['url'],'poster':poster,'poster_sha':poster_sha,'video_sha':hashlib.sha256(video_bytes).hexdigest(),'sticker':sticker['id'],'bot_id':bot_id,'bot_token':bot_token,'hook_token':hook_token,'recovery_code':recovery_code,'expired_code':expired_code}))
PY
if (( rich_current )); then "$python" tests/ops/rich_backup_restore_probe.py seed; fi
# Verify actual digest-only storage and real expiry in the disposable origin.
digest=$("$python" -c 'import hashlib,json,os; print(hashlib.sha256(json.load(open(os.path.join(os.environ["QA_PATH"],"fixture.json")))["recovery_code"].encode("ascii")).hexdigest())')
expired_digest=$("$python" -c 'import hashlib,json,os; print(hashlib.sha256(json.load(open(os.path.join(os.environ["QA_PATH"],"fixture.json")))["expired_code"].encode("ascii")).hexdigest())')
[[ "$digest" =~ ^[0-9a-f]{64}$ && "$expired_digest" =~ ^[0-9a-f]{64}$ ]]
[[ "$(docker compose --project-name "$origin" --env-file "$qa/$origin.env" -f "$origin_compose" exec -T db psql -U messenger -d messenger -Atc "SELECT count(*) FROM recovery_codes WHERE digest='$digest'")" == 1 ]]
docker compose --project-name "$origin" --env-file "$qa/$origin.env" -f "$origin_compose" exec -T db psql -v ON_ERROR_STOP=1 -U messenger -d messenger -c "UPDATE recovery_codes SET expires_at=now()-interval '1 second' WHERE digest='$expired_digest'"
"$python" - <<'PY'
import json, os
from pathlib import Path
import httpx
fixture=json.loads(Path(os.environ['QA_PATH'],'fixture.json').read_text())
with httpx.Client(base_url='http://127.0.0.1:'+os.environ['ORIGIN_PORT']+'/api/v1',timeout=10) as client:
    assert client.post('/auth/reset-password',json={'username':fixture['peer_name'],'code':fixture['expired_code'],'new_password':'expired-code-must-fail!'}).status_code==400
    assert client.get('/auth/recovery-codes',headers={'Authorization':'Bearer '+fixture['peer_token']}).raise_for_status().json()['count']==4
print('PASS: actual recovery code digest stored, expired code rejected')
PY
# Create an outgoing configuration and abandoned queued event in the
# isolated database while the running API has outgoing egress disabled.
# Avoid selecting a real external destination or executing a network send.
docker compose --project-name "$origin" --env-file "$qa/$origin.env" -f "$origin_compose" run --rm --no-deps --pull never -T app python - <<'PY'
import asyncio
from datetime import datetime, timedelta, timezone
from sqlalchemy import select
from app.core.config import settings
from app.core.database import AsyncSessionLocal, engine
from app.crypto.service import encrypt_text
from app.models import User, Chat, ChatMessage, MediaFile, OutgoingWebhook, OutgoingDelivery
from pathlib import Path
import os
import time
assert not settings.OUTGOING_WEBHOOK_ALLOWED_HOSTS
async def seed():
    async with AsyncSessionLocal() as db:
        owner=await db.scalar(select(User).where(User.username=="admin"))
        legacy_url="/media/2025/01/01/11111111111111111111111111111111.bin"
        legacy=Path(settings.MEDIA_DIR) / legacy_url.removeprefix("/media/")
        legacy.parent.mkdir(parents=True,exist_ok=True)
        legacy.write_bytes(b"legacy restore fixture")
        db.add(MediaFile(uploader_id=owner.id,path=legacy_url,original_name="legacy.txt",size=22))
        orphan=Path(settings.MEDIA_DIR)/"blobs/2025/01/01/22222222222222222222222222222222.bin"
        orphan.parent.mkdir(parents=True,exist_ok=True)
        orphan.write_bytes(b"synthetic orphan to test Docker move")
        old=time.time()-2*86400
        os.utime(orphan,(old,old))

        bot=await db.scalar(select(User).where(User.username=="restore-bot"))
        chat=await db.scalar(select(Chat).where(Chat.name=="Restore test"))
        message=await db.scalar(select(ChatMessage).where(ChatMessage.chat_id==chat.id).order_by(ChatMessage.id).limit(1))
        hook=OutgoingWebhook(chat_id=chat.id,bot_id=bot.id,name="Backup outgoing",
                             target_url="https://hooks.example.invalid/restore",trigger="!never-send",
                             secret_encrypted=encrypt_text("synthetic-restoration-key"),expires_at=datetime.now(timezone.utc)+timedelta(days=7))
        db.add(hook)
        await db.flush()
        db.add(OutgoingDelivery(webhook_id=hook.id,message_id=message.id,state="sending",attempts=1))
        await db.commit()
    await engine.dispose()
asyncio.run(seed())
PY
# Verify the actual independently built Alpine backend's atomic move and
# restoration on one synthetic orphan, and leave an unconsumed preview.
"$python" - <<'PYTHON'
import json, os
from pathlib import Path
import httpx
fixture_path=Path(os.environ['QA_PATH'],'fixture.json')
fixture=json.loads(fixture_path.read_text())
with httpx.Client(base_url='http://127.0.0.1:'+os.environ['ORIGIN_PORT']+'/api/v1',timeout=15,
                  headers={'Authorization':'Bearer '+fixture['token']}) as client:
    for action in ('quarantine','restore'):
        preview=client.post('/admin/storage/orphan-preview',json={'action':action}).raise_for_status().json()
        assert preview['count']==1 and preview['ticket'],preview
        result=client.post('/admin/storage/orphan-execute',json={'action':action,'ticket':preview['ticket'],
                           'password':os.environ['ADMIN_PASSWORD'],'confirm':True}).raise_for_status().json()
        assert result['processed']==1 and not result['errors'] and not result['needs_reconciliation'],result
    preview=client.post('/admin/storage/orphan-preview',json={'action':'quarantine'}).raise_for_status().json()
    assert preview['count']==1 and preview['ticket']
    fixture['maintenance_preview']=preview['ticket']
    events=client.get('/admin/audit?limit=100').raise_for_status().json()['entries']
    expected=['media.restore.result','media.restore.request','media.quarantine.result','media.quarantine.request']
    assert [row['action'] for row in events[:4]]==expected, events[:4]
    assert events[0]['target_id']==events[1]['id'] and events[2]['target_id']==events[3]['id']
    fixture['audit_entries']=events
    fixture_path.write_text(json.dumps(fixture))
print('PASS: actual Alpine backend atomic quarantine and restore; held preview for backup exclusion')
PYTHON
# Verify DB-enforced append-only semantics, not just absence of edit routes.
for statement in 'UPDATE admin_audit SET actor_id=actor_id' 'DELETE FROM admin_audit' 'TRUNCATE admin_audit'; do
    if docker compose --project-name "$origin" --env-file "$qa/$origin.env" -f "$origin_compose" exec -T db psql -U messenger -d messenger -v ON_ERROR_STOP=1 -c "$statement" >/dev/null 2>&1; then
        echo "FAIL: append-only audit accepted mutation" >&2; exit 1
    fi
done
echo 'PASS: DB append-only audit trigger rejects UPDATE, DELETE and TRUNCATE'

# Preserve a nonempty allowlist in the backup fixture only. The existing
# API container is started with an empty list; backup stops/starts that
# same container (does not recreate it). No external recipient is contacted.
if (( rich_current )); then "$python" tests/ops/rich_backup_restore_probe.py before-backup; fi
sed -i 's/^OUTGOING_WEBHOOK_ALLOWED_HOSTS=.*/OUTGOING_WEBHOOK_ALLOWED_HOSTS=hooks.example.invalid/' "$qa/$origin.env"
bash "$origin_install" backup "$qa/backup"
grep -Fxq 'OUTGOING_WEBHOOK_ALLOWED_HOSTS=hooks.example.invalid' "$qa/backup/installation.env"
if grep -Fq "admin:media-maintenance:ticket:" "$qa/backup/redis.json"; then echo "FAIL: transient preview ticket in backup"; exit 1; fi
sed -i 's/^OUTGOING_WEBHOOK_ALLOWED_HOSTS=.*/OUTGOING_WEBHOOK_ALLOWED_HOSTS=/' "$qa/$origin.env"

# Restore to a fresh project. When testing a runtime upgrade, build the
# destination images from the new checkout (old web listens on port 80).
# The prepare-only env is separate: restore must see no destination env.
if [[ -n "${QA_PREVIOUS_REF:-}" ]]; then
    MESSENGER_PROJECT="$restored" MESSENGER_ENV_FILE="$qa/prepare-restored.env" bash install.sh --prepare-images
else
    docker tag "$origin-api:local" "$restored-api:local"
    docker tag "$origin-web:local" "$restored-web:local"
fi
if bash install.sh restore "$qa/backup"; then echo 'FAIL: restored over existing origin' >&2; exit 1; fi
export MESSENGER_PROJECT="$restored" MESSENGER_ENV_FILE="$qa/$restored.env" MESSENGER_PORT="$RESTORED_PORT"
# Corruption must be detected before creating an env or any resource.
printf 'x' >> "$qa/backup/redis.json"
if bash install.sh restore "$qa/backup"; then echo 'FAIL: accepted corrupted backup' >&2; exit 1; fi
[[ ! -e "$MESSENGER_ENV_FILE" ]]
truncate -s -1 "$qa/backup/redis.json"
if (( rich_current )); then
    export QA_RICH_RESTORE_STARTED=$(date +%s)
    # Even explicitly inherited true flags must be stripped by restore.
    RICH_V1_WRITE_ENABLED=true TOTP_ENROLLMENT_ENABLED=true bash install.sh restore "$qa/backup"
    "$python" tests/ops/rich_backup_restore_probe.py restored-early
else
    bash install.sh restore "$qa/backup"
fi
compose_restored=(docker compose --project-name "$restored" --env-file "$qa/$restored.env" -f "$restored_compose")
[[ "$("${compose_restored[@]}" exec -T db psql -U messenger -d messenger -Atc 'SHOW server_version_num')" == 190000 ]]
[[ "$("${compose_restored[@]}" exec -T redis redis-cli INFO server | tr -d '\r' | sed -n 's/^redis_version://p')" == 8.12.2 ]]
docker inspect --format '{{range .Mounts}}{{println .Name .Destination}}{{end}}' "$("${compose_restored[@]}" ps -q db)" | grep -Fxq "${restored}_pg19_data /var/lib/postgresql"
echo 'PASS: restored PostgreSQL 19.0 / Redis 8.12.2 on separate new-major volumes'
grep -Fxq 'OUTGOING_WEBHOOK_ALLOWED_HOSTS=' "$qa/$restored.env"
[[ "$(docker compose --project-name "$restored" --env-file "$qa/$restored.env" -f "$restored_compose" exec -T db psql -U messenger -d messenger -Atc 'SELECT state FROM outgoing_deliveries')" == cancelled ]]
# The original queue and credential metadata remain intact.
[[ "$(docker compose --project-name "$origin" --env-file "$qa/$origin.env" -f "$origin_compose" exec -T db psql -U messenger -d messenger -Atc 'SELECT state FROM outgoing_deliveries')" == sending ]]
# Both database copies retain exactly one physical blob for the two image URLs.
ids=$("$python" -c 'import json,os;f=json.load(open(os.path.join(os.environ["QA_PATH"],"fixture.json")));print(str(f["media_id"])+","+str(f["duplicate_id"]))')
[[ "$ids" =~ ^[0-9]+,[0-9]+$ ]]
for project in "$origin" "$restored"; do
    [[ "$(docker compose --project-name "$project" --env-file "$qa/$project.env" -f "$(compose_file "$project")" exec -T db psql -U messenger -d messenger -Atc "SELECT count(DISTINCT blob_id) FROM media_files WHERE id IN ($ids) AND blob_id IS NOT NULL")" == 1 ]]
    [[ "$(docker compose --project-name "$project" --env-file "$qa/$project.env" -f "$(compose_file "$project")" exec -T db psql -U messenger -d messenger -Atc "SELECT count(*) FROM media_files WHERE id IN ($ids) AND blob_id IS NOT NULL")" == 2 ]]
done
echo 'PASS: backup preserves shared physical identity and independent logical media references'
# Major changes require logical backup/restore into a fresh project.
# Same-major updates retain existing rollback/backup tests.
if (( legacy_major )); then
    if MESSENGER_PROJECT="$origin" MESSENGER_ENV_FILE="$qa/$origin.env" MESSENGER_PORT="$ORIGIN_PORT" bash install.sh update "$qa/update-backup"; then
        echo 'FAIL: in-place old-major upgrade was allowed' >&2; exit 1
    fi
    [[ ! -e "$qa/update-backup" ]]
    for volume in pg19_data redis8_data; do
        if docker volume inspect "${origin}_$volume" >/dev/null 2>&1; then
            echo 'FAIL: old-major guard created new empty volume' >&2; exit 1
        fi
    done
    [[ "$(docker compose --project-name "$restored" --env-file "$qa/$restored.env" -f "$restored_compose" exec -T web id -u)" != 0 ]]
    printf 'PASS: major migration preserved original, in-place update blocked, restored web nonroot\n'
else
    MESSENGER_PROJECT="$origin" MESSENGER_ENV_FILE="$qa/$origin.env" MESSENGER_PORT="$ORIGIN_PORT" bash install.sh update "$qa/update-backup"
    if [[ -n "${QA_PREVIOUS_REF:-}" ]]; then
        compose_origin=(docker compose --project-name "$origin" --env-file "$qa/$origin.env" -f "$restored_compose")
        [[ "$("${compose_origin[@]}" exec -T web id -u)" != 0 ]]
        address=$("${compose_origin[@]}" port web 8080)
        [[ "${address##*:}" == "$ORIGIN_PORT" ]]
        printf 'PASS: new runtime uses nonroot web and preserves the published port\n'
    fi
fi
for project in "$origin" "$restored"; do
    expect_old=0
    [[ "$project" != "$origin" ]] || expect_old=1
    docker compose --project-name "$project" --env-file "$qa/$project.env" -f "$(compose_file "$project")" exec -T -e QA_EXPECT_OLD="$expect_old" app python - <<'PY_FRESH'
import os
import time
from pathlib import Path
from app.core.config import settings
path=Path(settings.MEDIA_DIR)/"blobs/2025/01/01/22222222222222222222222222222222.bin"
assert path.read_bytes()==b"synthetic orphan to test Docker move"
assert (time.time()-path.stat().st_mtime>=86400)==(os.environ["QA_EXPECT_OLD"]=="1")
PY_FRESH
done
echo 'PASS: orphan bytes preserved; restored copy intentionally restarts orphan age grace'

"$python" - <<'PY'
import hashlib
import json
import os
from pathlib import Path
import httpx

fixture=json.loads(Path(os.environ['QA_PATH'],'fixture.json').read_text())
brand=json.loads(Path('frontend/src/branding.json').read_text())
for port in ('ORIGIN_PORT','RESTORED_PORT'):
    web='http://127.0.0.1:'+os.environ[port]
    manifest=httpx.get(web+'/manifest.json',timeout=10).raise_for_status().json()
    assert manifest['name']==brand['name'] and manifest['short_name']==brand['short_name']
    assert manifest['start_url']=='/' and 'id' not in manifest and 'scope' not in manifest
    with httpx.Client(base_url=web+'/api/v1',timeout=10) as client:
        assert client.get('/openapi.json').raise_for_status().json()['info']['title']==brand['name']+' API'
        previous={'Authorization':'Bearer '+fixture['token']}
        assert client.get('/users/me',headers=previous).status_code == (200 if port=='ORIGIN_PORT' else 401)
        token=client.post('/auth/login',json={'username':'admin','password':os.environ['ADMIN_PASSWORD']}).raise_for_status().json()['access_token']
        client.headers['Authorization']='Bearer '+token
        assert client.get('/admin/audit?limit=100').raise_for_status().json()['entries']==fixture['audit_entries']
        assert client.get('/users/me').raise_for_status().json()['status']=='Restored status'
        assert client.get('/admin/media-settings').raise_for_status().json()['quality']==77
        assert client.get('/media/policy').raise_for_status().json()=={'max_upload_mb':7,'max_upload_bytes':7*1024**2}
        diagnostics=client.get('/admin/storage/orphan-report').raise_for_status().json()
        assert diagnostics['scanned_entries']>=0
        # Restore streams fresh files without applying archival metadata.
        # The 24-hour safety age intentionally restarts in the restored copy.
        if port=='ORIGIN_PORT':
            assert diagnostics['orphan_files']>=1,diagnostics
        else:
            assert diagnostics['orphan_files']==0,diagnostics
        assert client.post('/admin/storage/orphan-execute',json={'action':'quarantine',
            'ticket':fixture['maintenance_preview'],'confirm':True,'password':os.environ['ADMIN_PASSWORD']}).status_code==410
        assert 'paths' not in diagnostics and 'candidates' not in diagnostics

        history=client.get(f'/chats/{fixture["chat"]}/messages?scope=timeline&mark_read=false').raise_for_status().json()['messages']
        assert history[0]['content']=='Encrypted restore fixture' and history[0]['id']==fixture['id']
        assert next(row for row in history if row['id']==fixture['broadcast'])['group_mention']=='channel'
        assert hashlib.sha256(client.get(fixture['url']).raise_for_status().content).hexdigest()==fixture['sha']
        assert hashlib.sha256(client.get(fixture['duplicate']).raise_for_status().content).hexdigest()==fixture['sha']
        assert client.get(fixture['legacy']).raise_for_status().content==b'legacy restore fixture'
        hint={'kind':'image','raw_sha256':fixture['raw_sha'],'raw_size':fixture['raw_size'],
              'original_name':'restored-repeat.jpg','image_mime':'image/jpeg'}
        reused=client.post('/media/reuse',json=hint).raise_for_status().json()['media']
        assert reused['url'] not in (fixture['url'],fixture['duplicate'])
        assert hashlib.sha256(client.get(reused['url']).raise_for_status().content).hexdigest()==fixture['sha']
        peer_previous={'Authorization':'Bearer '+fixture['peer_token']}
        assert client.get('/users/me',headers=peer_previous).status_code==(200 if port=='ORIGIN_PORT' else 401)
        peer=client.post('/auth/login',json={'username':fixture['peer_name'],'password':fixture['peer_password']}).raise_for_status().json()['access_token']
        peer_headers={'Authorization':'Bearer '+peer}
        dnd=client.get('/users/me/dnd',headers=peer_headers).raise_for_status().json()
        assert dnd['dnd_until']==fixture['dnd_until'] and dnd['dnd_schedule']==fixture['dnd_schedule']
        assert client.get(fixture['duplicate'],headers=peer_headers).status_code==404
        assert client.get(fixture['legacy'],headers=peer_headers).status_code==404
        assert client.post('/media/reuse',headers=peer_headers,json=hint).raise_for_status().json()=={'media':None}
        thread=client.get(f'/chats/{fixture["chat"]}/threads/{fixture["id"]}/messages',headers=peer_headers).raise_for_status().json()['messages'][0]
        assert thread['id']==fixture['thread'] and thread['attachment']['name']=='restore.txt'
        assert client.get(fixture['file'],headers=peer_headers).raise_for_status().content==b'private restore attachment'
        assert hashlib.sha256(client.get(fixture['video'],headers=peer_headers).raise_for_status().content).hexdigest()==fixture['video_sha']
        assert hashlib.sha256(client.get(fixture['poster'],headers=peer_headers).raise_for_status().content).hexdigest()==fixture['poster_sha']
        assert any(item['message_id']==fixture['thread'] for item in client.get('/mentions/',headers=peer_headers).raise_for_status().json()['mentions'])
        assert any(item['message_id']==fixture['broadcast'] for item in client.get('/mentions/',headers=peer_headers).raise_for_status().json()['mentions'])
        assert any(item['message_id']==fixture['id'] for item in client.post('/search/messages',headers=peer_headers,json={'q':'Encrypted restore fixture'}).raise_for_status().json()['results'])
        assert next(item for item in client.get('/emojis/',headers=peer_headers).raise_for_status().json()['emojis'] if item['id']==fixture['sticker'])['can_delete'] is True
        bot_path=f'/admin/bots/{fixture["bot_id"]}'
        restored_copy=port=='RESTORED_PORT'
        assert client.get('/auth/recovery-codes',headers=peer_headers).raise_for_status().json()['count']==(0 if restored_copy else 4)
        if restored_copy:
            assert client.post('/auth/reset-password',json={'username':fixture['peer_name'],'code':fixture['recovery_code'],'new_password':'not-recovered-from-copy!'}).status_code==400
        bot_headers={'Authorization':'Bearer '+fixture['bot_token']}
        incoming_headers={'Authorization':'Bearer '+fixture['hook_token']}
        assert client.get('/bot/chats',headers=bot_headers).status_code==(401 if restored_copy else 200)
        assert client.post('/hooks/incoming',headers=incoming_headers,json={'event_id':'after-restore','text':'Synthetic integration event'}).status_code==(401 if restored_copy else 201)
        expected='revoked' if restored_copy else 'active'
        assert client.get(bot_path+'/tokens').raise_for_status().json()['tokens'][0]['status']==expected
        assert client.get(bot_path+'/webhooks').raise_for_status().json()['webhooks'][0]['status']==expected
        outgoing=client.get(bot_path+'/outgoing-webhooks').raise_for_status().json()
        assert outgoing['allowed_hosts']==[]
        assert outgoing['webhooks'][0]['status']==('revoked' if restored_copy else 'blocked')
        if restored_copy:
            new_key=client.post(bot_path+'/tokens',json={'name':'new key','scopes':['chats:read']}).raise_for_status().json()['token']
            assert client.get('/bot/chats',headers={'Authorization':'Bearer '+new_key}).status_code==200
            new_hook=client.post(bot_path+'/webhooks',json={'name':'new hook','chat_id':fixture['chat']}).raise_for_status().json()['token']
            assert client.post('/hooks/incoming',headers={'Authorization':'Bearer '+new_hook},json={'event_id':'new','text':'New integration event'}).status_code==201
print('PASS: consistent backup; restored encrypted history, media, file, thread, mention, search, sticker, profile and settings; old human, backup recovery and machine credentials rejected, outgoing queue cancelled and disabled, fresh keys usable; original remained intact after permitted update or major restore')
PY

if (( rich_current )); then "$python" tests/ops/rich_backup_restore_probe.py final; fi
