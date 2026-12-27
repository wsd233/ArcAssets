from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import patch
from zipfile import ZipFile
import io
import json

from PIL import Image
from scripts import update
from scripts.sources import API, apk_items, songlist, read
from scripts.update import OUT, convert, song_detail, version_key


class AssetTests(TestCase):
    def test_choose_images(self):
        with ZipFile(io.BytesIO(), 'w') as apk:
            for path in ['dl_song/base.jpg', 'dl_song/1080_base.jpg', 'dl_song/base_256.jpg',
                         'dl_song/3.jpg', 'dl_song/base_night.jpg', 'dl_song/base_ja.jpg',
                         'dl_song/1.aff', 'dl_song/base.ogg', 'other/base.jpg', '../base.jpg']:
                apk.writestr('assets/songs/'+path, b'')
            files = apk_items(apk, {'song'})
        self.assertEqual(set(files), {('song', v) for v in ['base', '3', 'base_ja', 'base_night']})
        self.assertTrue(files['song','base'].endswith('1080_base.jpg'))

    def test_safe_paths(self):
        with ZipFile(io.BytesIO(), 'w') as apk:
            for path in ['../id/base.jpg', 'id/base.ogg', 'id/1.aff', 'id/../../base.jpg']:
                apk.writestr('assets/songs/'+path, b'')
            self.assertEqual(apk_items(apk, {'id'}), {})

    @patch('sys.argv', ['update'])
    def test_official_failure_stops_update(self):
        with patch.object(update, 'read', side_effect=OSError('offline')) as fetch, \
             patch.object(update, 'build') as build:
            with self.assertRaisesRegex(OSError, 'offline'):
                update.main()
            fetch.assert_called_once_with(API)
            build.assert_not_called()

    @patch('sys.argv', ['update', '--force'])
    def test_force_update_uses_official_package(self):
        meta = json.loads((OUT/'version.json').read_bytes())
        with patch.object(update, 'read', return_value=json.dumps({'value': meta})) as fetch, \
             patch.object(update, 'Official') as official, patch.object(update, 'build') as build:
            update.main()
            fetch.assert_called_once_with(API)
            official.assert_called_once_with(meta)
            build.assert_called_once_with(official.return_value)

    def test_invalid_feed(self):
        with self.assertRaises(ValueError):
            songlist(b'{"songs":[]}')

    def test_localized_detail(self):
        titles = {'ja': '曲名', 'en': 'Title'}
        charts = [{'ratingClass': 0, 'rating': 5, 'chartDesigner': 'X', 'ratingPlus': True},
                  {'ratingClass': 3, 'rating': 11, 'jacketOverride': True, 'date': 1234,
                   'artist': 'B', 'title_localized': {'ja': '別名', 'en': 'Other'}}]
        source = dict(id='test', title_localized=titles, artist='A', difficulties=charts,
                      jackets=['base', '3'], idx=9, bg='test')
        self.assertEqual(song_detail(source), {
            'id': 'test', 'title_localized': {'ja': '曲名', 'en': 'Title'}, 'artist': 'A',
            'difficulties': [{'ratingClass': 0, 'rating': 5, 'ratingPlus': True},
                             {'ratingClass': 3, 'rating': 11, 'jacketOverride': True,
                              'artist': 'B', 'title_localized': {'ja': '別名', 'en': 'Other'}}],
        })

    def test_inscribed_preserves_class_and_alias(self):
        beyond = {'ratingClass': 3, 'rating': 11}
        inscribed = dict(beyond, ratingClassAlias=1, ratingPlus=True)
        for chart in (beyond, inscribed, dict(inscribed, jacketOverride=True)):
            with self.subTest(chart=chart):
                song = {'id': 'test', 'difficulties': [dict(chart, legacy11=True)]}
                self.assertEqual(song_detail(song)['difficulties'], [chart])

    def test_rating_plus_only_when_true(self):
        base = {'ratingClass': 3, 'rating': 9, 'jacketOverride': True}
        for flag in (True, False, None, 1, 'true'):
            with self.subTest(flag=flag):
                song = {'id': 'test', 'difficulties': [dict(base, ratingPlus=flag)]}
                detail = song_detail(song)['difficulties'][0]
                self.assertEqual(detail, dict(base, ratingPlus=True) if flag is True else base)

    def test_independent_overrides(self):
        base = {'ratingClass': 3, 'rating': 10}
        for overrides, expected in [
            ({'jacketOverride': False, 'title_localized': {}, 'artist': ''}, {}),
            ({'jacketOverride': True}, {'jacketOverride': True}),
            ({'title_localized': {'en': 'Alt'}}, {'title_localized': {'en': 'Alt'}}),
            ({'artist': 'Guest'}, {'artist': 'Guest'}),
        ]:
            with self.subTest(overrides=overrides):
                chart = dict(base, **overrides, bg='test', audioOverride=True)
                result = song_detail({'id': 'test', 'difficulties': [chart]})
                self.assertEqual(result['difficulties'], [base | expected])
                self.assertEqual(chart['bg'], 'test')

    def test_retired_detail(self):
        self.assertEqual(song_detail({'id': 'retired', 'deleted': True}),
                         dict(id='retired', title_localized={}, artist='', difficulties=[], deleted=True))

    def test_active_detail_omits_deleted(self):
        for source in ({'id': 'active'}, {'id': 'active', 'deleted': False}):
            self.assertNotIn('deleted', song_detail(source))

    def test_deleted_inherits_existing_song(self):
        song = dict(idx=127, id='particlearts', deleted=True)
        self.assertEqual(update.inherit_deleted([song]), {('particlearts', 'base')})
        self.assertIs(song['deleted'], True)
        self.assertEqual(song['title_localized']['en'], 'Particle Arts')
        self.assertEqual(song['artist'], 'Virtual Self')
        self.assertEqual(song_detail(song)['difficulties'], [
            dict(ratingClass=0, rating=3), dict(ratingClass=1, rating=6),
            dict(ratingClass=2, rating=8, ratingPlus=True)])

    def test_newly_deleted_keeps_all_jackets(self):
        old = dict(id='song', idx=5, deleted=False, artist='A', jackets=['3', 'base'],
                   difficulties=[dict(ratingClass=3, rating=10, jacketOverride=True)])
        with TemporaryDirectory() as tmp, patch.object(update, 'OUT', Path(tmp)/'v1'):
            out = update.OUT
            update.write_json(out/'songlist.json', {'songs': [old]})
            originals = {}
            for v in old['jackets']:
                for size in update.SIZES:
                    path = out/'songs/song'/f'{v}_{size}.jpg'
                    path.parent.mkdir(parents=True, exist_ok=True)
                    Image.new('RGB', (size, size), 'red' if v == '3' else 'blue').save(path)
                    originals[path] = path.read_bytes()
            for _ in range(2):
                songs = [dict(id='song', idx=6, deleted=True)]
                songs.extend(dict(id=f'other{i}', deleted=True) for i in range(574))
                update.build(SimpleNamespace(doc={'songs': songs}, version='7.0',
                                             items={('song', 'base'): 'unused'}))
                published = json.loads((out/'songlist.json').read_bytes())['songs'][0]
                self.assertEqual(published, dict(old, idx=6, deleted=True))
                self.assertEqual(json.loads((out/'songs/song/song.json').read_bytes()),
                                 song_detail(published))
                for path, raw in originals.items():
                    self.assertEqual(path.read_bytes(), raw)

    def test_active_and_unknown_songs_are_unchanged(self):
        songs = [dict(id='particlearts', idx=127), dict(id='retired', deleted=True)]
        expected = [song.copy() for song in songs]
        self.assertEqual(update.inherit_deleted(songs), set())
        self.assertEqual(songs, expected)
        with TemporaryDirectory() as tmp, patch.object(update, 'OUT', Path(tmp)):
            self.assertEqual(update.inherit_deleted(songs), set())
            self.assertEqual(songs, expected)

    def test_api_only(self):
        self.assertEqual(set(OUT.parent.iterdir()), {OUT})
        self.assertEqual({p.suffix for p in OUT.rglob('*') if p.is_file()}, {'.json', '.jpg'})

    def test_published_details(self):
        songs = json.loads((OUT/'songlist.json').read_bytes())['songs']
        self.assertEqual({p.name for p in (OUT/'songs').iterdir()}, {song['id'] for song in songs})
        for song in songs:
            with self.subTest(song=song['id']):
                result = json.loads((OUT/'songs'/song['id']/'song.json').read_bytes())
                expected = {'id', 'title_localized', 'artist', 'difficulties'}
                if song.get('deleted') is True:
                    expected.add('deleted')
                    self.assertIs(result.get('deleted'), True)
                self.assertEqual(set(result), expected)
                for key in ('id', 'title_localized', 'artist'):
                    if key in song:
                        self.assertEqual(result[key], song[key])
                charts = song.get('difficulties', [])
                self.assertEqual(len(result['difficulties']), len(charts))
                for detail, chart in zip(result['difficulties'], charts):
                    keys = {'ratingClass', 'rating'}
                    keys.update(k for k in ('title_localized', 'artist', 'jacketOverride') if chart.get(k))
                    if 'ratingClassAlias' in chart:
                        keys.add('ratingClassAlias')
                    if chart.get('ratingPlus') is True:
                        keys.add('ratingPlus')
                    self.assertEqual(detail, {k: chart[k] for k in keys})

    def test_version_response(self):
        info = json.loads((OUT/'version.json').read_bytes())
        self.assertEqual(set(info), {'version', 'songs', 'images'})
        self.assertEqual(info['songs'], len(list((OUT/'songs').glob('*/song.json'))))
        self.assertEqual(info['images'], len(list((OUT/'songs').glob('*/*.jpg'))))

    def test_versions(self):
        self.assertGreater(version_key('7.3.11c'), version_key('7.3.9c'))

    def test_jpegs(self):
        image = io.BytesIO()
        Image.new('RGB', (768,758), 'green').save(image, 'JPEG')
        with TemporaryDirectory() as tmp:
            convert(image.getvalue(), Path(tmp), '3')
            for n in [256, 512]:
                with Image.open(Path(tmp)/f'3_{n}.jpg') as out:
                    self.assertEqual(out.format, 'JPEG')
                    self.assertEqual(out.size, (n,n))

    @patch('urllib.request.build_opener')
    def test_no_full_download(self, build):
        response = build.return_value.open.return_value.__enter__.return_value
        response.status = 200
        with self.assertRaises(ValueError):
            read('https://example.org/test', 1, (0,0))
        response.read.assert_not_called()
