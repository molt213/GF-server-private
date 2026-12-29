"""Synthetic, offline regression for the real Python restore/admission/session paths."""
import builtins
from contextlib import ExitStack, contextmanager, redirect_stderr, redirect_stdout
import importlib
import io
import json
import os
from pathlib import Path
import sys
import threading
import zipfile
from urllib.parse import urlencode
from unittest.mock import patch

ROOT = Path(__file__).absolute().parents[1]
WAIT = 10
UID = '9000002'  # Deliberately the same synthetic identity in both slots.
L1 = 'content/player/l1.json'
MAIL = 'content/player/mail.json'
LEDGER = 'data/quest_claim_ledger.json'
OLD_STAMP = '20000101-000000'
RETURN_STAMP = '20000102-000000'
B_STAMP = '20000103-000000'


def need(condition, reason):
    if not condition:
        raise AssertionError(reason)


def wait(event):
    if not event.wait(WAIT):
        raise TimeoutError('fixture synchronization did not complete')


class Job(threading.Thread):
    def __init__(self, action):
        super().__init__(daemon=True)
        self.action = action
        self.done = threading.Event()
        self.result = self.error = None

    def run(self):
        try:
            self.result = self.action()
        except BaseException as exc:
            self.error = exc
        finally:
            self.done.set()

    def finish(self):
        wait(self.done)
        self.join(WAIT)
        need(not self.is_alive(), 'worker did not terminate')
        if self.error is not None:
            raise self.error
        return self.result


def request(server, path, data, admin=False, *, method='POST', host='127.0.0.1'):
    # Supply only transport objects. Do not replace request admission, dispatch,
    # session checks, restore, or the atomic save primitive.
    h = object.__new__(server.Handler)
    h.path, h.client_address = path, ('127.0.0.1', 0)
    h.connection = type('MemoryPeer', (), {'getsockname': lambda self: ('127.0.0.1', 0)})()
    content = (json.dumps(data) if admin else urlencode(data)).encode('ascii')
    h.rfile = io.BytesIO(content)
    h.headers = {'Host': host, 'Content-Length': str(len(content))}
    if admin:
        h.headers.update({'X-GF-Admin': '1', 'Content-Type': 'application/json'})
    replies = []
    h._send = lambda code, body, ctype=None, *args, **kwargs: replies.append((code, body, ctype))
    if method == 'GET':
        h.do_GET()
    else:
        h.do_POST()
    need(len(replies) == 1, 'not exactly one response')
    code, body, ctype = replies[0]
    if isinstance(body, bytes) and ctype != 'application/zip':
        body = body.decode('utf-8')
    return code, body


def signed(server, session, action, payload):
    uid, sign = session
    wire = server.gfcrypto.encode_bytes(json.dumps(payload), sign)
    return request(server, '/index.php/1000' + action, {'uid': uid, 'outdatacode': wire})


def login(server):
    code, body = request(server, '/index.php/1000Index/getUidEnMicaQueue', {'openid': '', 'sid': ''})
    need(code == 200 and body.startswith('#'), 'queue login failed')
    row = json.loads(server.gfcrypto.decode(body[1:], server.gfcrypto.QUEUE_KEY))
    need(row['uid'] == UID and row['is_username_exist'] is True and bool(row['sign']), 'wrong login state')
    need(server.sign_of(row['uid']) == row['sign'], 'new login session not registered')
    return row['uid'], row['sign']


def profile(server, session, intro):
    return signed(server, session, 'Friend/setIntro', {'intro': intro})


def admin(server, value):
    return request(server, '/admin/api/player', {'fields': {'gem': value}}, admin=True)


def restore(server, stamp):
    return request(server, '/admin/api/save/restore', {'stamp': stamp}, admin=True)


def admin_ok(reply):
    code, body = reply
    need(code == 200, 'unexpected management response')
    row = json.loads(body)
    need(row['ok'] is True, 'management operation was not committed')
    return row


class Accounts:
    def __init__(self, root, live, backup, server, state):
        self.root, self.live, self.backup = root, live, backup
        self.server, self.state = server, state
        self.bind_server()

    def bind_server(self):
        # Legacy backup helpers build paths directly from BASE. Point them at
        # the synthetic filesystem only; the guarded module still runs unchanged.
        need(Path(self.server.__file__) == self.root / 'server/gfserver.py', 'foreign server module')
        self.server.BASE = str(self.live)

    def cold(self):
        importlib.reload(self.server)
        self.bind_server()

    def disk(self, rel=L1):
        return json.loads((self.live / rel).read_bytes())

    def intro(self):
        return self.disk().get('user_friend_info', {}).get('intro')

    def active(self, expected):
        need(self.disk()['user_info']['name'] == expected, 'wrong active save')
        need(self.disk(MAIL)[0]['title'] == expected, 'mail crossed slots')
        need(self.disk(LEDGER)['slot_probe'] == expected, 'quest ledger crossed slots')

    def write(self, session, value):
        code, body = profile(self.server, session, value)
        need(code == 200 and self.server.gfcrypto.decode(body, session[1]) == b'[]', 'valid profile write not acknowledged')
        need(self.intro() == value, 'valid profile write did not reach disk')

    def stale(self, session, value):
        before = (self.disk(), self.disk(MAIL), self.disk(LEDGER))
        code, body = profile(self.server, session, value)
        after = (self.disk(), self.disk(MAIL), self.disk(LEDGER))
        need(code < 500, 'stale-session request failed internally')
        if before != after:
            need(self.intro() == value, 'unexpected state mutation on stale request')
            return True
        if code == 200 and not body.startswith('error:'):
            need(self.server.gfcrypto.decode(body, session[1]) == b'[]', 'unrecognized stale-session response')
            return True
        need(code in (401, 403, 409, 423) or (code == 200 and body.startswith('error:')),
             'request did not explicitly reject an old session')
        return False


def same_uid(accounts):
    server = accounts.server
    accounts.active('synthetic-a')
    a = login(server)
    accounts.write(a, 'saved-on-a')
    accounts.cold()
    # Restart without any switch must still accept the existing login.
    accounts.write(a, 'retained-on-a')
    # Assign distinct synthetic backup labels, not a clock sleep or substituted save.
    with patch.object(server, '_admin_next_backup_stamp', return_value=RETURN_STAMP):
        row = admin_ok(restore(server, OLD_STAMP))
    need(row['backup_stamp'] == RETURN_STAMP, 'first restore did not report its real snapshot')
    accounts.cold()
    accounts.active('synthetic-b')
    reused_b = accounts.stale(a, 'stale-at-b-before-login')
    b = login(server)
    reused_b_again = accounts.stale(a, 'stale-at-b-after-login')
    accounts.write(b, 'saved-on-b')
    with patch.object(server, '_admin_next_backup_stamp', return_value=B_STAMP):
        row = admin_ok(restore(server, RETURN_STAMP))
    need(row['backup_stamp'] == B_STAMP, 'return restore did not report its real snapshot')
    saved_b = accounts.backup / B_STAMP
    need(json.loads((saved_b / L1).read_bytes())['user_friend_info']['intro'] == 'saved-on-b', 'B progress did not survive the switch')
    accounts.cold()
    accounts.active('synthetic-a')
    need(accounts.intro() == 'retained-on-a', 'A progress was lost or mixed')
    reused_a = accounts.stale(a, 'stale-at-a')
    reused_other = accounts.stale(b, 'stale-from-b')
    again = login(server)
    reused_after_login = accounts.stale(a, 'stale-after-a-login')
    reused_b_after_login = accounts.stale(b, 'stale-b-after-a-login')
    accounts.write(again, 'new-a-login')
    return any((reused_b, reused_b_again, reused_a, reused_other, reused_after_login, reused_b_after_login))


def restore_during_write(accounts):
    server, state = accounts.server, accounts.state
    entered, release, observed = (threading.Event() for _ in range(3))
    disk_commit, drain_wait, restore_reply = (threading.Event() for _ in range(3))
    real_save, real_replace, real_wait = state.save, os.replace, threading.Condition.wait
    writer = Job(lambda: admin(server, 17))

    def switch():
        reply = admin_ok(restore(server, OLD_STAMP))
        restore_reply.set()
        return reply

    def observe_switch():
        try:
            return switch()
        finally:
            observed.set()

    switching = Job(observe_switch)

    def hold_save(doc, note=''):
        if threading.current_thread() is writer:
            entered.set()
            wait(release)
        return real_save(doc, note)

    def observe_replace(src, dst, *args, **kwargs):
        result = real_replace(src, dst, *args, **kwargs)
        if threading.current_thread() is switching and Path(dst) == accounts.live / L1:
            disk_commit.set()
            observed.set()
        return result

    def observe_wait(condition, *args, **kwargs):
        # Observe a real Condition wait, not an arbitrary time window. The fixed
        # restore waits on its drain condition; old restore actually replaces L1.
        if threading.current_thread() is switching:
            drain_wait.set()
            observed.set()
        return real_wait(condition, *args, **kwargs)

    with (patch.object(state, 'save', hold_save), patch.object(os, 'replace', observe_replace),
          patch.object(threading.Condition, 'wait', observe_wait)):
        writer.start()
        try:
            wait(entered)
            switching.start()
            wait(observed)
            early = disk_commit.is_set() or restore_reply.is_set()
            if not early and drain_wait.is_set():
                accounts.active('synthetic-a')
        finally:
            release.set()
            try:
                admin_ok(writer.finish())
            finally:
                if switching.ident is not None:
                    receipt = switching.finish()
    need(early or drain_wait.is_set(), 'no independently signaled restore boundary')
    if not early:
        accounts.active('synthetic-b')
        old = accounts.backup / receipt['backup_stamp'] / L1
        need(json.loads(old.read_bytes())['user_info']['gem'] == '17', 'snapshot lost the in-flight write')
        need(accounts.disk()['user_info'].get('gem') != '17', 'in-flight write landed in B')
    return early


def drain_scenarios(accounts):
    server, state = accounts.server, accounts.state
    session = login(server)
    accounts.write(session, 'before-drain')
    entered, release = threading.Event(), threading.Event()
    real_save = state.save
    writer = Job(lambda: admin(server, 23))

    def hold_save(doc, note=''):
        if threading.current_thread() is writer:
            entered.set()
            wait(release)
        return real_save(doc, note)

    first, expired, cancelled, next_ticket, after_error = ('1' * 32, '2' * 32, '3' * 32, '4' * 32, '5' * 32)
    draining = Job(lambda: server.begin_account_drain(first, WAIT))
    with patch.object(state, 'save', hold_save), ExitStack() as workers:
        writer.start()
        try:
            wait(entered)
            draining.start()
            need(server.wait_account_drain_started(WAIT) is True, 'admission did not close')
            late = Job(lambda: admin(server, 91))
            game = Job(lambda: profile(server, session, 'rejected-during-drain'))
            late.start()
            workers.callback(late.finish)
            game.start()
            workers.callback(game.finish)
            code, body = late.finish()
            game_code, game_body = game.finish()
            need(code in (409, 423, 503) and body, 'a fresh management write was not explicitly rejected')
            need(game_code in (409, 423, 503) or (game_code == 200 and game_body.startswith('error:')),
                 'a fresh game write was not explicitly rejected')
            need(not draining.done.is_set(), 'drain responded before the admitted writer saved')
            need(accounts.disk()['user_info'].get('gem') != '91' and accounts.intro() == 'before-drain',
                 'a new writer touched the previously active account')
        finally:
            release.set()
            admin_ok(writer.finish())
            approved = draining.finish() if draining.ident is not None else None
    need(approved is True and accounts.disk()['user_info']['gem'] == '23', 'drain lost the admitted write')
    need(admin(server, 92)[0] in (409, 423, 503), 'successful Android drain reopened before exit')
    need(server.cancel_account_drain(first) is True, 'matching owner could not abandon the drain')
    admin_ok(admin(server, 24))

    # A controlled zero duration is a timeout input, not a substitute for
    # observing another thread. The writer cannot finish until we release it.
    for ticket, cancel in ((expired, False), (cancelled, True)):
        entered.clear()
        release.clear()
        writer = Job(lambda: admin(server, 25))
        pending = Job(lambda: server.begin_account_drain(ticket, WAIT if cancel else 0))
        with patch.object(state, 'save', hold_save):
            writer.start()
            try:
                wait(entered)
                pending.start()
                if cancel:
                    need(server.wait_account_drain_started(WAIT) is True, 'cancel test never reached closed admission')
                    need(server.cancel_account_drain(ticket) is True, 'matching cancellation rejected')
                need(pending.finish() is False, 'timed-out or cancelled attempt was approved')
            finally:
                release.set()
                admin_ok(writer.finish())
                if pending.ident is not None:
                    pending.finish()
        need(accounts.disk()['user_info']['gem'] == '25', 'failed drain lost the admitted write')
        admin_ok(admin(server, 26))

    need(server.begin_account_drain(next_ticket, WAIT) is True, 'fresh ticket cannot drain')
    need(server.cancel_account_drain(cancelled) is False and server.cancel_account_drain(expired) is False,
         'late cancellation modified a new ticket')
    need(admin(server, 93)[0] in (409, 423, 503), 'late cancellation reopened admission')
    need(server.cancel_account_drain(next_ticket) is True, 'owner failed to reopen')
    with patch.object(state, 'save', side_effect=OSError('synthetic save fault')):
        need(admin(server, 94)[0] == 500, 'save fault did not reach the request boundary')
    need(server.begin_account_drain(after_error, WAIT) is True, 'exception leaked a writer admission')
    need(server.cancel_account_drain(after_error) is True, 'admission did not reopen after failure')
    admin_ok(admin(server, 27))
    accounts.active('synthetic-b')
    need(accounts.disk()['user_info']['gem'] == '27', 'post-error write did not persist')


class AndroidFixtureError(AssertionError):
    pass


def android_need(condition, reason):
    if not condition:
        raise AndroidFixtureError(reason)


def slot_archive(path, source):
    path.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(path, 'w') as archive:
        for rel in (L1, MAIL, LEDGER):
            archive.write(source / rel, rel)


def saved_tree(live):
    """Snapshot only the fixture's save state, not the normal request audit log."""
    view = {}
    for name in ('content', 'data', 'backup', 'saves', '.account-slots', '.active-account'):
        top = live / name
        if not top.exists():
            continue
        for path in (top, *sorted(top.rglob('*'))):
            view[path.relative_to(live)] = None if path.is_dir() else (path.read_bytes(), path.stat().st_mtime_ns)
    return view


@contextmanager
def observe_save_writes(live):
    """Record real mutations, including staging work which is later removed."""
    writes = []

    def note(file):
        if isinstance(file, int):
            return  # The existing synthetic guard still validates descriptor use.
        path = Path(os.path.abspath(os.fsdecode(file)))
        if path.is_relative_to(live) and not path.is_relative_to(live / 'logs'):
            writes.append(True)

    def watch_open(opener):
        def observed(file, mode='r', *args, **kwargs):
            if any(flag in mode for flag in 'wax+'):
                note(file)
            return opener(file, mode, *args, **kwargs)
        return observed

    low_open = os.open

    def watch_fd(file, flags, *args, **kwargs):
        if flags & (os.O_WRONLY | os.O_RDWR | os.O_CREAT | os.O_TRUNC | os.O_APPEND):
            note(file)
        return low_open(file, flags, *args, **kwargs)

    def watch_change(operation, count):
        def observed(*args, **kwargs):
            for file in args[:count]:
                note(file)
            return operation(*args, **kwargs)
        return observed

    with (ExitStack() as stack, patch.object(builtins, 'open', watch_open(builtins.open)),
          patch.object(io, 'open', watch_open(io.open)), patch.object(os, 'open', watch_fd)):
        for name, count in (('rename', 2), ('replace', 2), ('remove', 1), ('unlink', 1),
                            ('mkdir', 1), ('rmdir', 1), ('utime', 1)):
            stack.enter_context(patch.object(os, name, watch_change(getattr(os, name), count)))
        yield writes


def android_request(accounts, route, payload):
    server = accounts.server
    before = saved_tree(accounts.live)
    generation = server._ACCOUNT_GENERATION
    # Observe the real drain, not a replacement admission decision.
    with (observe_save_writes(accounts.live) as writes,
          patch.object(server, '_begin_account_drain', wraps=server._begin_account_drain) as drain):
        code, body = request(server, route, payload, admin=True)
    changed = before != saved_tree(accounts.live) or generation != server._ACCOUNT_GENERATION
    if changed:
        return True
    if code >= 500:
        raise RuntimeError('Android management request failed internally')
    row = json.loads(body)
    android_need(isinstance(row, dict), 'management response must be an object')
    android_need(code != 404, 'management route did not dispatch')
    return (bool(writes) or drain.called or not 400 <= code < 500
            or row.get('ok') is not False or not isinstance(row.get('error'), str) or '管理台' not in row['error'])


def setup_android_case(accounts, fixture, *, managed):
    live = accounts.live
    fixture.setup_slot(live, UID, fixture.letter(UID, 2, 'synthetic-a'), name='synthetic-a')
    source = accounts.backup / OLD_STAMP
    fixture.setup_slot(source, UID, fixture.letter(UID, 3, 'synthetic-b'), name='synthetic-b')
    for directory, slot in ((live, 'synthetic-a'), (source, 'synthetic-b')):
        (directory / LEDGER).write_text(json.dumps({'slot_probe': slot}), encoding='utf-8')
    slot_archive(live / 'saves/SyntheticB.gfsave.zip', source)
    if managed:
        (live / '.active-account').write_bytes(b'new\n')
        generation = live / '.account-slots/generation'
        generation.parent.mkdir()
        generation.write_bytes(b'1' * 32)
        slot_archive(live / '.account-slots/stored/new.gfsave.zip', live)
        slot_archive(live / '.account-slots/stored/legacy.gfsave.zip', source)


def verify_android_case(accounts, fixture, route, payload, *, managed):
    setup_android_case(accounts, fixture, managed=managed)
    server = accounts.server

    def register_runtime(begin, cancel, wait_started, stop):
        raise RuntimeError('test must not launch the live runtime')

    # Reload with the actual launcher.runpy init_globals key and CPython's
    # Android API-level signal (Chaquopy Python 3.11 can report linux).
    # Keep real launch signals for unmanaged upgrades as well as managed saves.
    with (patch.dict(vars(server), _register_live_runtime=register_runtime),
          patch.object(sys, 'platform', 'linux'),
          patch.object(sys, 'getandroidapilevel', lambda: 30, create=True)):
        accounts.cold()
        accounts.active('synthetic-a')
        android_need(server._ACCOUNT_GENERATION == ('1' * 32 if managed else ''), 'wrong initial generation')
        # Loopback/Host checking must win over the Android-specific refusal.
        before = saved_tree(accounts.live)
        with observe_save_writes(accounts.live) as writes:
            code, body = request(server, route, payload, admin=True, host='example.invalid')
        if code >= 500:
            raise RuntimeError('management authorization failed internally')
        wrong_order = (bool(writes) or before != saved_tree(accounts.live) or code != 403
                       or '回环' not in json.loads(body).get('error', ''))
        failed = android_request(accounts, route, payload) or wrong_order
        if not failed:
            # These controls run only after measuring the rejection: they must
            # not obscure a real cross-slot write or include their own writes.
            player = admin_ok(request(server, '/admin/api/player', {}, admin=True, method='GET'))
            android_need(player['name'] == 'synthetic-a', 'management read no longer reflects active save')
            admin_ok(admin(server, 28))
            android_need(accounts.disk()['user_info']['gem'] == '28', 'ordinary write did not persist')
            code, body = request(server, '/admin/api/save/export', {}, admin=True)
            android_need(code == 200 and isinstance(body, bytes), 'backup export stopped working')
            with zipfile.ZipFile(io.BytesIO(body)) as archive:
                android_need(json.loads(archive.read(L1))['user_info']['gem'] == '28', 'export is not of the active save')
    return failed


def android_old_routes(accounts, fixture):
    live = accounts.live
    live.rename(live.with_name('completed-original-fixture'))
    failures = []
    for marker, route, payload in (
            ('FAIL_ANDROID_RESTORE', '/admin/api/save/restore', {'stamp': OLD_STAMP}),
            ('FAIL_ANDROID_APPLY', '/admin/api/slots/apply', {'name': 'SyntheticB'})):
        failed = False
        label = marker.removeprefix('FAIL_ANDROID_').lower()
        for managed in (True, False):
            failed |= verify_android_case(accounts, fixture, route, payload, managed=managed)
            live.rename(live.with_name(f'completed-{label}-{managed}'))
        # The exact same valid input must still succeed outside Android.
        setup_android_case(accounts, fixture, managed=False)
        accounts.cold()
        accounts.active('synthetic-a')
        code, body = request(accounts.server, route, payload, admin=True)
        if code >= 500:
            raise RuntimeError('non-Android management request failed internally')
        receipt = json.loads(body)
        android_need(code == 200 and receipt.get('ok') is True, 'non-Android positive control did not commit')
        accounts.active('synthetic-b')
        live.rename(live.with_name(f'completed-{label}-desktop'))
        if failed:
            failures.append(marker)
    return failures


def main():
    sys.path.insert(0, str(ROOT / 'tools'))
    from test_isolation import require_isolated_root
    from test_copy_runtime import enter_copy, reject_foreign_modules

    guarded = require_isolated_root(ROOT)
    enter_copy(guarded)
    need(not sys.argv[1:], 'no arguments accepted')
    import test_v022_seed_mail_business as fixture

    need(Path(fixture.__file__) == guarded / 'tools/test_v022_seed_mail_business.py', 'foreign fixture module')
    with fixture.synthetic_files(guarded) as work:
        live = work / 'live'
        fixture.setup_slot(live, UID, fixture.letter(UID, 2, 'synthetic-a'), name='synthetic-a')
        backup = live / 'backup'
        fixture.setup_slot(backup / OLD_STAMP, UID, fixture.letter(UID, 3, 'synthetic-b'), name='synthetic-b')
        for directory, slot in ((live, 'synthetic-a'), (backup / OLD_STAMP, 'synthetic-b')):
            (directory / LEDGER).write_text(json.dumps({'slot_probe': slot}), encoding='utf-8')
        import state

        with fixture.bind_player(state, live):
            import gfserver
            reject_foreign_modules(guarded)
            accounts = Accounts(guarded, live, backup, gfserver, state)
            reused = same_uid(accounts)
            early = restore_during_write(accounts)
            failures = []
            if reused:
                failures.append('FAIL_SAME_UID_REUSE')
            if early:
                failures.append('FAIL_INFLIGHT_WRITES')
            if not failures:
                drain_scenarios(accounts)
            try:
                failures.extend(android_old_routes(accounts, fixture))
            except (AssertionError, OSError) as exc:
                raise AndroidFixtureError('Android synthetic fixture or control failed') from exc
    return failures


if __name__ == '__main__':
    try:
        with redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
            failures = main()
    except AndroidFixtureError:
        print('SWITCH_BUSINESS_FIXTURE_ERROR')
        raise SystemExit(3) from None
    except BaseException as exc:
        tb = exc.__traceback__
        while tb.tb_next is not None:
            tb = tb.tb_next
        print('SWITCH_BUSINESS_ERROR', type(exc).__name__, Path(tb.tb_frame.f_code.co_filename).name, tb.tb_lineno)
        raise SystemExit(2) from None
    if failures:
        print('\n'.join(failures))
        raise SystemExit(1)
    print('SWITCH_BUSINESS_OK')
