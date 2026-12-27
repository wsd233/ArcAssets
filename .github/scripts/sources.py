import io
import json
import re
import time
import urllib.error
import urllib.request
from urllib.parse import urlsplit
from zipfile import ZipFile

API = 'https://webapi.lowiro.com/webapi/serve/static/bin/arcaea/apk'
MIB = 1024 * 1024
ART = re.compile(r'(?:1080_)?(base(?:_night|_ja)?|[0-9]{1,2})\.jpg')
ID = re.compile(r'[A-Za-z0-9_-]{1,128}')


class NoRedirects(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None


def read(url, limit=8*MIB, span=None):
    headers = {'User-Agent': 'ArcAssets/1.0', 'Accept-Encoding': 'identity'}
    if span:
        a, b = span
        headers['Range'] = f'bytes={a}-{b}'
    for attempt in range(3):
        try:
            request = urllib.request.Request(url, headers=headers)
            with urllib.request.build_opener(NoRedirects()).open(request, timeout=20) as response:
                if span:
                    value = response.headers.get('Content-Range', '')
                    if response.status != 206 or not re.fullmatch(rf'bytes {a}-{b}/\d+', value):
                        raise ValueError('CDN did not honor a byte range')
                elif response.status != 200:
                    raise ValueError('unexpected HTTP status')
                data = response.read(limit + 1)
                if len(data) > limit or (span and len(data) != b-a+1):
                    raise ValueError('invalid response length')
                return (data, int(value.split('/')[-1])) if span else data
        except (OSError, urllib.error.URLError):
            if attempt == 2:
                raise
            time.sleep(2 ** attempt)


class Archive(io.RawIOBase):
    def __init__(self, url):
        host = urlsplit(url)
        if host.scheme != 'https' or not (host.hostname or '').endswith(('.lowiro.com', '.lowiro-cdn.net')):
            raise ValueError('unexpected CDN')
        self.url = url
        self.pos = 0
        _, self.size = read(url, 1, (0, 0))

    def seekable(self):
        return True

    def tell(self):
        return self.pos

    def seek(self, offset, whence=0):
        self.pos = (0, self.pos, self.size)[whence] + offset
        if self.pos < 0:
            raise OSError('negative offset')
        return self.pos

    def read(self, n=-1):
        n = min(n, self.size-self.pos) if n >= 0 else self.size-self.pos
        if n <= 0:
            return b''
        if n > 32*MIB:
            raise ValueError('oversized ZIP member')
        data, total = read(self.url, n, (self.pos, self.pos+n-1))
        if total != self.size:
            raise ValueError('archive changed')
        self.pos += n
        return data


def songlist(raw):
    doc = json.loads(raw.decode('utf-8-sig'))
    songs = doc['songs']
    ids = set()
    for song in songs:
        sid = song['id']
        if not ID.fullmatch(sid) or sid in ids:
            raise ValueError('invalid or duplicate ID')
        ids.add(sid)
        if not song.get('deleted') and not (song.get('title_localized') and song.get('difficulties')):
            raise ValueError(f'incomplete song: {sid}')
    if len(ids) < 575:
        raise ValueError('incomplete international songlist')
    return doc


def apk_items(archive, ids):
    selected = {}
    for path in archive.namelist():
        m = re.fullmatch(r'assets/songs/([A-Za-z0-9_-]+)/([^/]+)', path)
        if not m:
            continue
        folder, file = m.groups()
        sid = folder if folder in ids else folder.removeprefix('dl_')
        match = ART.fullmatch(file)
        if sid not in ids or not match:
            continue
        key = sid, match[1]
        if key not in selected or file.startswith('1080_'):
            selected[key] = path
    return selected


class Official:
    def __init__(self, metadata, local=None):
        self.version = metadata['version']
        self.archive = ZipFile(local if local else Archive(metadata['url']))
        self.doc = songlist(self.get('assets/songs/songlist'))
        self.items = apk_items(self.archive, {s['id'] for s in self.doc['songs']})

    def get(self, path):
        info = self.archive.getinfo(path)
        if not 0 < info.file_size <= 8*MIB or info.compress_size > 8*MIB:
            raise ValueError('invalid member size')
        return self.archive.read(info)
