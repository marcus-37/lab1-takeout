"""通过 GitHub REST API 推送本地 main 到远端（本机 git 的 HTTPS 连接被重置，但 api.github.com 可达）。"""
import base64
import hashlib
import io
import json
import os
import subprocess
import urllib.error
import urllib.request

REPO = 'marcus-37/lab1-takeout'
API = 'https://api.github.com'
ROOT = r'D:\codes\wry\lab1-takeout'
CACHE = os.path.join(ROOT, 'lab4', 'blob_cache.json')


def git(*args):
    return subprocess.run(['git', '-C', ROOT] + list(args), capture_output=True, check=True).stdout.decode('utf-8')


def get_token():
    p = subprocess.run(['git', '-C', ROOT, 'credential', 'fill'], input=b'protocol=https\nhost=github.com\n\n',
                       capture_output=True, check=True)
    for line in p.stdout.decode().splitlines():
        if line.startswith('password='):
            return line.split('=', 1)[1]
    raise SystemExit('no token')


TOKEN = get_token()


def api(method, path, payload=None):
    url = API + path
    data = json.dumps(payload).encode('utf-8') if payload is not None else None
    req = urllib.request.Request(url, data=data, method=method, headers={
        'Authorization': 'Bearer ' + TOKEN,
        'Accept': 'application/vnd.github+json',
        'Content-Type': 'application/json',
        'User-Agent': 'lab4-push-script',
    })
    try:
        with urllib.request.urlopen(req, timeout=90) as r:
            return json.loads(r.read().decode('utf-8'))
    except urllib.error.HTTPError as e:
        print('HTTP', e.code, method, path)
        print(e.read().decode('utf-8', 'replace')[:800])
        raise


def blob_sha(content: bytes) -> str:
    return hashlib.sha1(b'blob %d\0' % len(content) + content).hexdigest()


local_sha = git('rev-parse', 'HEAD').strip()
print('local sha', local_sha)
remote = api('GET', '/repos/%s/git/ref/%s' % (REPO, 'heads/main'))
remote_sha = remote['object']['sha']
print('remote sha', remote_sha)
if remote_sha == local_sha:
    print('already up to date')
    raise SystemExit(0)

commit_raw = git('cat-file', 'commit', local_sha)
head, _, message = commit_raw.partition('\n\n')
message = message + '\n' if not message.endswith('\n') else message
meta = {}
for line in head.splitlines():
    k, _, v = line.partition(' ')
    meta.setdefault(k, []).append(v)
assert meta['parent'] == [remote_sha]

files = [f for f in git('diff', '--name-only', remote_sha, local_sha).splitlines() if f.strip()]
print('files to push:', len(files), flush=True)

cache = json.load(io.open(CACHE, encoding='utf-8')) if os.path.exists(CACHE) else {}
tree_items = []
todo = []
for f in files:
    content = open(os.path.join(ROOT, f), 'rb').read()
    sha = blob_sha(content)
    tree_items.append({'path': f, 'mode': '100644', 'type': 'blob', 'sha': sha})
    if cache.get(f) != sha:
        todo.append((f, content, sha))

print('need upload:', len(todo), flush=True)
from concurrent.futures import ThreadPoolExecutor


def up(item):
    f, content, sha = item
    blob = api('POST', '/repos/%s/git/blobs' % REPO, {
        'content': base64.b64encode(content).decode('ascii'),
        'encoding': 'base64',
    })
    assert blob['sha'] == sha, (blob['sha'], sha)
    return f, sha


if todo:
    with ThreadPoolExecutor(max_workers=8) as ex:
        for f, sha in ex.map(up, todo):
            cache[f] = sha
    json.dump(cache, io.open(CACHE, 'w', encoding='utf-8'))
print('blobs ready', len(cache), flush=True)

base_tree = git('rev-parse', remote_sha + '^{tree}').strip()
tree = api('POST', '/repos/%s/git/trees' % REPO, {'base_tree': base_tree, 'tree': tree_items})
local_tree = git('rev-parse', local_sha + '^{tree}').strip()
print('remote tree', tree['sha'], 'local tree', local_tree, 'match', tree['sha'] == local_tree, flush=True)


def who(raw):
    from datetime import datetime, timedelta, timezone
    name, _, rest = raw.partition(' <')
    email, _, tail = rest.partition('> ')
    ts, tz = tail.split()
    sign = 1 if tz[0] == '+' else -1
    off = timedelta(hours=int(tz[1:3]), minutes=int(tz[3:5])) * sign
    dt = datetime.fromtimestamp(int(ts), tz=timezone(off))
    return {'name': name, 'email': email, 'date': dt.isoformat()}


payload = {
    'message': message,
    'tree': tree['sha'],
    'parents': [remote_sha],
    'author': who(meta['author'][0]),
    'committer': who(meta['committer'][0]),
}
new_commit = api('POST', '/repos/%s/git/commits' % REPO, payload)
print('new commit', new_commit['sha'], 'equals local:', new_commit['sha'] == local_sha, flush=True)
api('PATCH', '/repos/%s/git/refs/%s' % (REPO, 'heads/main'), {'sha': new_commit['sha'], 'force': False})
print('ref updated', flush=True)
