"""Focused, synthetic release-seed contracts; no player or game-module imports."""
import copy
import importlib.util
import json
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).absolute().parents[1]
MAIL_PATH = 'content/player/mail.json'
MAIL_KEYS = '''ammo bp_pay chip code coins commander_uniform content core end_time equip_ids
fairy_ids furniture gem gem_pay gift gun_id id if_locked if_read if_received item_ids mp mre part
remark sangvis skin start_time sub_id title type user_exp user_id vehicle_component'''.split()
OWNER = '9000000'  # Synthetic fixture; never used as an account.


def baseline_module():
    """Load only the repository's release converter; do not build assets."""
    filename = ROOT / 'android-server' / 'tools' / 'make_assets.py'
    spec = importlib.util.spec_from_file_location('_seed_test_old_packager', filename)
    baseline = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(baseline)
    return baseline


def baseline_conversion(rows):
    return json.loads(baseline_module().clean_bytes(MAIL_PATH, json.dumps(rows).encode()))


def fixture_mail():
    rows = []
    for i in range(30):
        row = dict.fromkeys(MAIL_KEYS, '')
        row.update(id=str(i + 1), user_id=OWNER if i == 29 else '0', title=f'通知 {i}',
                   content=f'合成正文\n{i}', item_ids='45-2', if_read='0', if_received='0',
                   if_locked=0, start_time='1780000000', end_time='1880000000',
                   type='14' if i == 29 else '6', code='synthetic-placeholder' if i < 12 else '')
        rows.append(row)
    return rows


class SeedContract(unittest.TestCase):
    def test_thirty_mail_rows_preserved_except_unverified_code(self):
        original = fixture_mail()
        self.assertEqual(len(original), 30)
        self.assertEqual(sum(bool(row['code']) for row in original), 12)
        unchanged = copy.deepcopy(original)
        if BASELINE:
            actual = baseline_conversion(original)
        else:
            from prepare_v022_seeds import sanitize_mail
            actual = sanitize_mail(original, OWNER)
        self.assertEqual(len(actual), 30, 'release must not replace inbox with an empty template')
        self.assertEqual(actual, [dict(row, code='') for row in unchanged])
        self.assertEqual(original, unchanged, 'do not mutate source rows')

    def test_old_seed_removes_identity_not_progress(self):
        data = {'user_info': {'id': OWNER, 'user_id': OWNER, 'name': '指挥官',
                              'sign': 'synthetic', 'open_id': 'synthetic',
                              'app_guard_id': 'synthetic', 'app_guard_num': '1',
                              'channel_id': 'example', 'is_bind': '1'},
                'user_friend_info': {'f_userid': OWNER, 'name': '指挥官', 'intro': 'synthetic'},
                'friend_with_user_info': [{'user_id': '9100010'}],
                'authentication_url': 'https://example.invalid/?x=synthetic',
                'sangvis_with_user_info': [{'sign': '5'}],
                'fetter_with_user': [{'fetter_id': '10', 'milestone': '30'}],
                'gun_with_user_info': [{'id': '1', 'gun_id': '2', 'user_id': OWNER}],
                'mission_with_user_info': [{'mission_id': '1', 'win_counter': '1'}]}
        before = copy.deepcopy(data)
        if BASELINE:
            actual = json.loads(baseline_module().clean_l1(json.dumps(data).encode()))
        else:
            from prepare_v022_seeds import sanitize_old
            actual = sanitize_old(data)
        self.assertEqual(actual['authentication_url'], '', 'no remote identity URL in release')
        self.assertEqual(actual['friend_with_user_info'], [])
        self.assertEqual(actual['user_friend_info']['intro'], '')
        self.assertEqual([actual['user_info'][k] for k in
                          ('sign', 'open_id', 'app_guard_id', 'app_guard_num', 'channel_id', 'is_bind')],
                         ['', '', '', '0', '', '0'])
        for key in ('gun_with_user_info', 'mission_with_user_info', 'sangvis_with_user_info', 'fetter_with_user'):
            self.assertEqual(actual[key], before[key])
        self.assertEqual(data, before)

    def test_candidate_integrity_checks_fail_closed(self):
        import io
        import warnings
        import zipfile
        from prepare_v022_seeds import SeedError, parse, read_member, sanitize_mail, verify_candidate

        with self.assertRaises(SeedError):
            parse(b'{"x":1,"x":2}')
        with self.assertRaises(SeedError):
            parse(b'{"x":NaN}')
        for change in ({'user_id': '9100010'}, {'id': '02'}, {'if_received': '1'},
                       {'end_time': '1'}, {'content': 'https://example.invalid/'}):
            rows = fixture_mail()
            rows[0].update(change)
            with self.subTest(field=tuple(change)), self.assertRaises(SeedError):
                sanitize_mail(rows, OWNER)
        with self.assertRaises(SeedError):
            verify_candidate({'new.seed.zip': b'fixture only'})
        for other in (MAIL_PATH, MAIL_PATH.upper()):
            buf = io.BytesIO()
            with warnings.catch_warnings():
                warnings.simplefilter('ignore', UserWarning)
                with zipfile.ZipFile(buf, 'w') as z:
                    z.writestr(MAIL_PATH, b'[]')
                    z.writestr(other, b'[]')
            with zipfile.ZipFile(buf) as z, self.assertRaises(SeedError):
                read_member(z, MAIL_PATH, 32)
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, 'w') as z:
            z.writestr(MAIL_PATH, b'[]')
        with zipfile.ZipFile(buf) as z, self.assertRaises(SeedError):
            read_member(z, MAIL_PATH, 1)


if __name__ == '__main__':
    if Path.cwd() != ROOT:
        raise SystemExit('run seed checks from the repository root')
    sys.path.insert(0, str(ROOT / 'tools'))
    BASELINE = '--baseline' in sys.argv
    if BASELINE:
        sys.argv.remove('--baseline')
    unittest.main()
