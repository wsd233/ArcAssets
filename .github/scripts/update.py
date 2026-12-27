import argparse
import io
import json
import re
import shutil
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from PIL import Image, ImageOps
from .sources import API, Official, read

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT/'public/v1'
SIZES = (256, 512)
VARIANT = re.compile(r'base(?:_ja|_night)?|[0-9]{1,2}')
Image.MAX_IMAGE_PIXELS = 4096 * 4096


def write_json(path, obj):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, ensure_ascii=False, allow_nan=False, separators=(',', ':'))+'\n', encoding='utf-8')


def convert(raw, directory, variant):
    directory.mkdir(parents=True, exist_ok=True)
    with Image.open(io.BytesIO(raw), formats=('JPEG',)) as img:
        if not (128 <= min(img.size) and max(img.size) <= 4096 and 0.9 <= img.width/img.height <= 1.1):
            raise ValueError('invalid jacket dimensions')
        rgb = ImageOps.exif_transpose(img).convert('RGB')
        for size in SIZES:
            out = ImageOps.fit(rgb, (size, size), Image.Resampling.LANCZOS)
            out.save(directory/f'{variant}_{size}.jpg', 'JPEG', quality=89, optimize=True, progressive=True)


def difficulty_detail(chart):
    detail = {'ratingClass': chart['ratingClass']}
    if 'ratingClassAlias' in chart:
        detail['ratingClassAlias'] = chart['ratingClassAlias']
    detail['rating'] = chart['rating']
    if chart.get('ratingPlus') is True:
        detail['ratingPlus'] = True
    for key in ('title_localized', 'artist'):
        if chart.get(key):
            detail[key] = chart[key]
    if chart.get('jacketOverride') is True:
        detail['jacketOverride'] = True
    return detail


def song_detail(song):
    detail = {
        'id': song['id'],
        'title_localized': song.get('title_localized', {}),
        'artist': song.get('artist', ''),
        'difficulties': [difficulty_detail(d) for d in song.get('difficulties', [])],
    }
    if song.get('deleted') is True:
        detail['deleted'] = True
    return detail


def validate(directory):
    from .sources import songlist
    doc = songlist((directory/'songlist.json').read_bytes())
    spec = json.loads((directory/'version.json').read_bytes())
    if set(spec) != {'version', 'songs', 'images'}:
        raise ValueError('unexpected version.json fields')
    expected = {'version.json', 'songlist.json'}
    for song in doc['songs']:
        sid = song['id']
        expected.add(f'songs/{sid}/song.json')
        if json.loads((directory/f'songs/{sid}/song.json').read_bytes()) != song_detail(song):
            raise ValueError(f'invalid per-song file: {sid}')
        required = set() if song.get('deleted') else {'base'}
        required.update(str(d['ratingClass']) for d in song.get('difficulties', []) if d.get('jacketOverride'))
        variants = song['jackets']
        if not required.issubset(variants):
            raise ValueError(f'missing artwork: {sid}')
        for v in variants:
            if not VARIANT.fullmatch(v):
                raise ValueError('invalid artwork variant')
            for size in SIZES:
                name = f'songs/{sid}/{v}_{size}.jpg'
                expected.add(name)
                with Image.open(directory/name) as img:
                    if img.format != 'JPEG' or img.size != (size, size):
                        raise ValueError(name)
                    img.verify()
    actual = {p.relative_to(directory).as_posix() for p in directory.rglob('*') if p.is_file()}
    if actual != expected or spec['songs'] != len(doc['songs']) or spec['images'] != sum(p.endswith('.jpg') for p in actual):
        raise ValueError('unexpected output inventory')
    print(f"Validated {spec['songs']} songs, {spec['images']} JPEGs ({spec['version']})")


def inherit_deleted(songs):
    path = OUT/'songlist.json'
    if not path.is_file():
        return set()
    previous = {s['id']: s for s in json.loads(path.read_bytes())['songs']}
    inherited = set()
    for song in songs:
        sid = song['id']
        if song.get('deleted') is not True or sid not in previous:
            continue
        old = previous[sid]
        for key, value in old.items():
            if key not in ('id', 'idx', 'deleted', 'jackets'):
                song[key] = value
        for variant in old.get('jackets', []):
            if not VARIANT.fullmatch(variant):
                raise ValueError(f'invalid artwork variant for {sid}')
            inherited.add((sid, variant))
    return inherited


def build(source):
    inherited = inherit_deleted(source.doc['songs'])
    items = source.items.keys() | inherited
    with tempfile.TemporaryDirectory(dir=ROOT, prefix='.stage-') as tmp:
        stage = Path(tmp)/'v1'
        def process(item):
            sid, variant = item
            directory = stage/'songs'/sid
            if item not in inherited:
                convert(source.get(source.items[item]), directory, variant)
                return
            directory.mkdir(parents=True, exist_ok=True)
            for size in SIZES:
                name = f'{variant}_{size}.jpg'
                shutil.copyfile(OUT/'songs'/sid/name, directory/name)
        with ThreadPoolExecutor(max_workers=4) as pool:
            for n, _ in enumerate(pool.map(process, items), 1):
                if n % 100 == 0:
                    print('Processed', n, flush=True)
        variants = {}
        for sid, key in items:
            variants.setdefault(sid, []).append(key)
        for song in source.doc['songs']:
            sid = song['id']
            song['jackets'] = sorted(variants.get(sid, []))
            write_json(stage/'songs'/sid/'song.json', song_detail(song))
        write_json(stage/'songlist.json', source.doc)
        images = len(items) * len(SIZES)
        write_json(stage/'version.json', dict(version=source.version,
                   songs=len(source.doc['songs']), images=images))
        validate(stage)
        OUT.parent.mkdir(exist_ok=True)
        if OUT.exists():
            OUT.rename(Path(tmp)/'previous')
        try:
            stage.rename(OUT)
        except Exception:
            if (Path(tmp)/'previous').exists():
                (Path(tmp)/'previous').rename(OUT)
            raise


def version_key(value):
    if not re.fullmatch(r'\d+(?:\.\d+){1,3}c?', value):
        raise ValueError('invalid version')
    return tuple(map(int, value.rstrip('c').split('.')))


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--force', action='store_true')
    parser.add_argument('--check', action='store_true')
    parser.add_argument('--apk', type=Path)
    parser.add_argument('--version')
    args = parser.parse_args()
    if args.check:
        return validate(OUT)
    if args.apk:
        if not args.version:
            parser.error('--apk requires --version')
        version_key(args.version)
        return build(Official({'version': args.version}, args.apk))
    current = json.loads((OUT/'version.json').read_bytes())['version'] if OUT.exists() else None
    meta = json.loads(read(API))['value']
    latest = version_key(meta['version'])
    if current:
        installed = version_key(current)
        if latest <= installed and not args.force:
            return validate(OUT)
        if latest < installed:
            raise ValueError('Refusing downgrade')
    print('Checking official package', meta['version'])
    build(Official(meta))


if __name__ == '__main__':
    main()
