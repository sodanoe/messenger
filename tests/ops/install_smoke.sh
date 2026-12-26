#!/usr/bin/env bash
# Real fresh-install and repeat-install smoke test. Never targets a live stack.
set -euo pipefail
cd -- "$(dirname -- "${BASH_SOURCE[0]}")/../.."
python=${PYTHON:-python3}
"$python" -c 'from websockets.sync.client import connect' || { echo "Install websockets>=13 or set PYTHON to the test virtualenv" >&2; exit 1; }
qa=$(mktemp -d "${TMPDIR:-/tmp}/messenger-install-qa.XXXXXXXX")
unset POSTGRES_PASSWORD JWT_SECRET CRYPTO_KEY ADMIN_USERNAME COOKIE_SECURE
export MESSENGER_ENV_FILE="$qa/installation.env"
export MESSENGER_PROJECT="messenger-install-qa-$(openssl rand -hex 8)"
export MESSENGER_BIND=127.0.0.1
export MESSENGER_PORT
MESSENGER_PORT=$("$python" -c 'import socket;s=socket.socket();s.bind(("127.0.0.1",0));print(s.getsockname()[1])')
export ADMIN_PASSWORD
ADMIN_PASSWORD=$(openssl rand -hex 16)
legacy_volume="${MESSENGER_PROJECT}_db_data"
cleanup() {
    docker volume rm "$legacy_volume" >/dev/null 2>&1 || true
    if [[ -f "$MESSENGER_ENV_FILE" ]]; then
        if ! docker compose --project-name "$MESSENGER_PROJECT" --env-file "$MESSENGER_ENV_FILE" -f deploy/selfhost/compose.yml down -v --remove-orphans; then
            printf 'Cleanup failed; isolated project: %s, env: %s\n' "$MESSENGER_PROJECT" "$MESSENGER_ENV_FILE" >&2
            return 1
        fi
    fi
    docker image rm "$MESSENGER_PROJECT-api:local" "$MESSENGER_PROJECT-web:local" >/dev/null 2>&1 || true
    rm -rf -- "$qa"
}
trap cleanup EXIT

# A legacy volume must cause a pre-start failure, not an empty new database.
docker volume create "$legacy_volume" >/dev/null
if bash install.sh --offline; then
    echo 'FAIL: old-major install guard allowed an unsafe install' >&2; exit 1
fi
[[ ! -e "$MESSENGER_ENV_FILE" ]]
for volume in pg19_data redis8_data; do
    if docker volume inspect "${MESSENGER_PROJECT}_$volume" >/dev/null 2>&1; then
        echo 'FAIL: old-major install created empty new volume' >&2; exit 1
    fi
done
docker volume rm "$legacy_volume" >/dev/null
echo 'PASS: old-major install refused before creating any new resources'
bash install.sh --prepare-images
bash install.sh --offline
compose=(docker compose --project-name "$MESSENGER_PROJECT" --env-file "$MESSENGER_ENV_FILE" -f deploy/selfhost/compose.yml)
[[ "$("${compose[@]}" exec -T web id -u)" != 0 ]]
"${compose[@]}" exec -T web nginx -t
printf 'PASS: standalone Nginx runs without root and has valid configuration\n'
"${compose[@]}" exec -T app sh -c 'test -s /app/LICENSE && test -s /app/THIRD_PARTY_NOTICES.md'

"$python" - <<'PY'
import json
import os
import urllib.error
import urllib.request
from html.parser import HTMLParser

from websockets.sync.client import connect

base = 'http://127.0.0.1:' + os.environ['MESSENGER_PORT']

def fetch(path, data=None, token=None):
    headers = {'Content-Type': 'application/json'}
    if token:
        headers['Authorization'] = 'Bearer ' + token
    body = json.dumps(data).encode() if data is not None else None
    with urllib.request.urlopen(urllib.request.Request(base + path, data=body, headers=headers), timeout=10) as response:
        return response.read()

class EntryAssets(HTMLParser):
    def __init__(self):
        super().__init__()
        self.assets = set()
    def handle_starttag(self, tag, attrs):
        attributes = dict(attrs)
        if tag == 'script' and attributes.get('type') == 'module' and attributes.get('src'):
            self.assets.add(attributes['src'])
        if tag == 'link' and attributes.get('rel') == 'modulepreload':
            self.assets.add(attributes['href'])

with urllib.request.urlopen(base + '/', timeout=10) as response:
    html = response.read()
    assert b'<div id="root">' in html
    assert response.headers['Cache-Control'] == 'no-cache'
    assert "script-src 'self'" in response.headers['Content-Security-Policy']
    assert response.headers['X-Content-Type-Options'] == 'nosniff'
    assert response.headers['X-Frame-Options'] == 'DENY'
    assert response.headers['Referrer-Policy'] == 'no-referrer'
parser = EntryAssets()
parser.feed(html.decode())
assert parser.assets and all(path.startswith('/assets/') and path.endswith('.js') for path in parser.assets)
for path in parser.assets:
    with urllib.request.urlopen(base + path, timeout=10) as response:
        assert 'javascript' in response.headers['Content-Type']
        assert 'immutable' in response.headers['Cache-Control']
        assert response.headers['X-Content-Type-Options'] == 'nosniff'
        assert response.read()
with urllib.request.urlopen(base + '/version.json', timeout=10) as response:
    assert response.headers['Cache-Control'] == 'no-store'
    assert json.load(response)['version']
try:
    fetch('/assets/missing-build-qa.js')
except urllib.error.HTTPError as error:
    assert error.code == 404
else:
    raise AssertionError('Missing hashed asset must not return the SPA')
print('PASS: SPA CSP and privacy headers, immutable JS assets, version no-store, missing asset 404')
assert b'Sergey Nogin (sodanoe)' in fetch('/LICENSE.txt')
notices = fetch('/THIRD_PARTY_NOTICES.txt')
assert b'react@' in notices and b'format@0.2.2' in notices and b'highlightjs-vue@1.0.0' in notices
assert b'vite@' in notices and b'rolldown@' in notices
print('PASS: distributed project license and third-party frontend notices')

assert json.loads(fetch('/health/ready'))['status'] == 'ready'
for route in ('/saved/', '/threads/following', '/api/v1/saved/', '/api/v1/threads/following'):
    try:
        fetch(route)
    except urllib.error.HTTPError as error:
        assert error.code == 401 and 'application/json' in error.headers['Content-Type']
    else:
        raise AssertionError(f'Unauthenticated API route returned SPA or data: {route}')
print('PASS: legacy saved/followed threads and v1 route through Nginx return JSON 401')

assert '$defs' in json.loads(fetch('/api/v1/ws/schema.json'))
page = fetch('/api/v1/docs')
assert b'/api/v1/docs/assets/swagger-ui-bundle.js' in page
assert b'cdn.jsdelivr' not in page
for filename in ('swagger-ui-bundle.js', 'swagger-ui.css', 'redoc.standalone.js'):
    assert len(fetch('/api/v1/docs/assets/' + filename)) > 10000
assert b'fonts.googleapis' not in fetch('/api/v1/redoc')
try:
    fetch('/api/v1/media/private.jpg')
except urllib.error.HTTPError as error:
    assert error.code == 401
else:
    raise AssertionError('Private media unexpectedly accessible')
login = json.loads(fetch('/api/v1/auth/login', {'username': 'admin', 'password': os.environ['ADMIN_PASSWORD']}))
token = login['access_token']
ticket = json.loads(fetch('/api/v1/auth/ws/ticket', {}, token))['ticket']
with connect(base.replace('http:', 'ws:', 1) + '/api/v1/ws?ticket=' + ticket, open_timeout=10) as ws:
    ws.send('ping:sync')
    for _ in range(5):
        if json.loads(ws.recv(timeout=5))['type'] == 'pong':
            break
    else:
        raise AssertionError('No WebSocket heartbeat acknowledgement')
chat = json.loads(fetch('/api/v1/chats/group', {'name': 'Install smoke', 'member_ids': []}, token))['id']
fetch(f'/api/v1/chats/{chat}/messages', {'content': 'Persisted test message'}, token)
assert json.loads(fetch(f'/api/v1/chats/{chat}/messages?mark_read=false', token=token))['messages'][0]['content'] == 'Persisted test message'
print('PASS: offline install, local API docs, SPA, health, schema, private media, admin login, WebSocket, chat and message')
PY
before=$(sha256sum "$MESSENGER_ENV_FILE" | cut -d' ' -f1)
bash install.sh --offline
[[ "$before" == "$(sha256sum "$MESSENGER_ENV_FILE" | cut -d' ' -f1)" ]]
"$python" - <<'PY'
import json
import os
import urllib.request

base = 'http://127.0.0.1:' + os.environ['MESSENGER_PORT']

def fetch(path, data=None, token=None):
    headers = {'Content-Type': 'application/json'}
    if token:
        headers['Authorization'] = 'Bearer ' + token
    body = json.dumps(data).encode() if data is not None else None
    with urllib.request.urlopen(urllib.request.Request(base + path, data=body, headers=headers), timeout=10) as response:
        return json.load(response)

token = fetch('/api/v1/auth/login', {'username': 'admin', 'password': os.environ['ADMIN_PASSWORD']})['access_token']
chat = next(item for item in fetch('/api/v1/chats/', token=token)['chats'] if item['name'] == 'Install smoke')
assert fetch(f'/api/v1/chats/{chat["id"]}/messages?mark_read=false', token=token)['messages'][0]['content'] == 'Persisted test message'
print('PASS: repeated install preserved env, account and encrypted history')
PY
