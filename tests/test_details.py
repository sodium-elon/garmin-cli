"""Exercise CLI → PersonalClient → mocked transport → actual FIT parser."""
import io
import json
import tempfile
import unittest
from contextlib import redirect_stdout, redirect_stderr
from email.message import Message
from pathlib import Path
from unittest.mock import patch
from urllib.error import HTTPError
from zipfile import ZipFile

from garmin_cli import client
from garmin_cli.main import main
from garmin_cli.personal import BASE_URL, TOKEN_PATH, PersonalClient
from test_fit import synthetic_fit, u16, u32


class DetailsTests(unittest.TestCase):
    def test_patch_release_version_matches_manifest(self):
        import tomllib
        from garmin_cli import __version__
        root = Path(__file__).resolve().parents[1]
        manifest = tomllib.loads((root / 'pyproject.toml').read_text())
        locked = tomllib.loads((root / 'uv.lock').read_text())
        self.assertRegex(__version__, r'^\d+\.\d+\.\d+$')
        self.assertEqual(manifest['project']['version'], __version__)
        self.assertEqual(next(p['version'] for p in locked['package'] if p['name'] == 'garmin-cli'), __version__)

    def run_cli(self, garmin):
        out, err = io.StringIO(), io.StringIO()
        with patch('garmin_cli.main.connect', return_value=garmin), redirect_stdout(out), redirect_stderr(err):
            code = main(['--verbose', 'activities', 'details', '42'])
        return code, out.getvalue(), err.getvalue()

    def test_cli_details_downloads_fit_and_shares_cache_without_legacy_details(self):
        raw = synthetic_fit([(18, [])] + [
            (20, [u32(253, 1000000000 + i), u16(7, 250 + i)]) for i in range(10)])
        buffer = io.BytesIO()
        with ZipFile(buffer, 'w') as archive:
            archive.writestr('original/activity.fit', raw)
        calls = []
        def send(request, timeout):
            calls.append(request.full_url)
            if request.full_url == BASE_URL + TOKEN_PATH:
                self.assertEqual(request.get_method(), 'POST')
                return io.BytesIO(b'synthetic-token')
            self.assertEqual(request.full_url, BASE_URL + '/download-service/files/activity/42')
            self.assertEqual(request.get_header('Authorization'), 'Bearer synthetic-token')
            return io.BytesIO(buffer.getvalue())
        with tempfile.TemporaryDirectory() as directory:
            garmin = PersonalClient('synthetic-key', Path(directory), transport=send)
            code, out, err = self.run_cli(garmin)
            self.assertEqual((code, err), (0, ''))
            details = json.loads(out)
            self.assertEqual(details['activityId'], 42)
            self.assertEqual(len(details['activityDetailMetrics']), 10)
            self.assertEqual(details['activityDetailMetrics'][0], {'metrics': [1631065600000, 250]})
            self.assertEqual(client.get_activity_details(garmin, '42', max_chart_size=1), details)
            self.assertEqual(client.get_activity_splits(garmin, '42'), {'activityId': 42, 'lapDTOs': []})
            self.assertEqual(client.get_activity_hr_zones(garmin, '42'), [])
        self.assertEqual(calls, [BASE_URL + TOKEN_PATH, BASE_URL + '/download-service/files/activity/42'])

    def test_cli_details_auth_failure_is_failclosed(self):
        calls = []
        def send(request, timeout):
            calls.append(request.full_url)
            if request.full_url == BASE_URL + TOKEN_PATH:
                return io.BytesIO(b'synthetic-token')
            self.assertEqual(request.full_url, BASE_URL + '/download-service/files/activity/42')
            raise HTTPError(request.full_url, 403, 'PRIVATE', Message(), io.BytesIO(b'PRIVATE'))
        with tempfile.TemporaryDirectory() as directory:
            code, out, err = self.run_cli(PersonalClient('synthetic-key', Path(directory), transport=send))
        self.assertEqual(code, 75)
        self.assertEqual(out, '')
        self.assertIn('authorization rejected', err)
        self.assertNotIn('PRIVATE', err)
        self.assertNotIn('Traceback', err)
        self.assertEqual(len(calls), 2)

    def test_cli_details_malformed_archive_is_failclosed_and_not_cached(self):
        calls = []
        def send(request, timeout):
            calls.append(request.full_url)
            if request.full_url == BASE_URL + TOKEN_PATH:
                return io.BytesIO(b'synthetic-token')
            self.assertEqual(request.full_url, BASE_URL + '/download-service/files/activity/42')
            return io.BytesIO(b'PK-PRIVATE-invalid')
        with tempfile.TemporaryDirectory() as directory:
            garmin = PersonalClient('synthetic-key', Path(directory), transport=send)
            for _ in range(2):
                code, out, err = self.run_cli(garmin)
                self.assertEqual(code, 1)
                self.assertEqual(out, '')
                self.assertNotIn('PRIVATE', err)
                self.assertNotIn('Traceback', err)
                self.assertEqual(garmin._fit_cache, {})
        self.assertEqual(calls, [BASE_URL + TOKEN_PATH] +
                         [BASE_URL + '/download-service/files/activity/42'] * 2)
