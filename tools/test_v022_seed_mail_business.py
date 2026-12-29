"""Run only from a registered physical isolation copy, with synthetic mailboxes."""
import builtins
from contextlib import ExitStack, chdir, contextmanager, redirect_stderr, redirect_stdout
import io
import json
import os
from pathlib import Path
import socket
import sys
import tempfile
from unittest.mock import patch

ROOT = Path(__file__).absolute().parents[1]
NOW = 1780000000


def need(condition, message):
    if not condition:
        raise AssertionError(message)


def letter(owner, quantity, title):
    return {'id': '1', 'user_id': owner, 'type': '6', 'code': '', 'title': title,
            'content': '合成公告正文', 'item_ids': f'45-{quantity}', 'if_locked': 0,
            'if_read': '0', 'if_received': '0', 'start_time': str(NOW - 60),
            'end_time': str(NOW + 86400), 'remark': ''}


def setup_slot(directory, owner, mail, *, name=''):
    player = directory / 'content/player'
    player.mkdir(parents=True)
    (directory / 'data').mkdir()
    (directory / 'logs').mkdir()
    l1 = {'user_info': {'id': owner, 'user_id': owner, 'lv': '1', 'name': name}, 'item_with_user_info': [],
          'user_record': {'simulation_ticket_day': str(((NOW + 28800) // 86400) * 86400 - 28800)},
          'kalina_with_user_info': {'click_time': str(NOW), 'send_mail_time': str(NOW)}}
    (player / 'l1.json').write_text(json.dumps(l1), encoding='utf-8')
    (player / 'mail.json').write_text(json.dumps([mail], ensure_ascii=False), encoding='utf-8')


@contextmanager
def synthetic_files(guarded):
    """No imports here. Both guarded CLIs enter this scope before importing even state."""
    need(guarded == ROOT == Path.cwd(), 'mixed test roots')
    server = guarded / 'server'
    names = {p.stem for p in server.glob('*.py')} | {'handlers_impl'}
    need(not any(k.partition('.')[0] in names for k in sys.modules), 'business modules already loaded')
    baseline = {server / 'data/cdn' / f'stc_{kind}{suffix}.{ext}'
                for kind, ext in (('package', 'zip'), ('version', 'json')) for suffix in ('', '.orig')}
    with tempfile.TemporaryDirectory(prefix='v022-business-', dir=guarded / '.tmp') as directory:
        work = Path(directory)
        (work / 'logs').mkdir()
        violations = []

        def deny(*args, **kwargs):
            violations.append(True)
            raise AssertionError('outside the synthetic data or offline boundary')

        def verify_path(file, readonly=False):
            if isinstance(file, int):
                deny()
            path = Path(os.path.abspath(os.fsdecode(file)))
            if not path.is_relative_to(work):
                table = path.parent == server / 'data/stc' and path.suffix == '.json'
                if not readonly or not (table or path in baseline):
                    deny()

        def checked(opener):
            def open_file(file, mode='r', *args, **kwargs):
                verify_path(file, mode in ('r', 'rt', 'rb'))
                return opener(file, mode, *args, **kwargs)
            return open_file

        low_open = os.open

        def open_fd(file, flags, *args, **kwargs):
            if kwargs.get('dir_fd') is not None:
                deny()
            verify_path(file, not flags & (os.O_WRONLY | os.O_RDWR | os.O_CREAT | os.O_TRUNC | os.O_APPEND))
            return low_open(file, flags, *args, **kwargs)

        def checked_change(operation, paths):
            def change(*args, **kwargs):
                if any(name.endswith('dir_fd') and value is not None for name, value in kwargs.items()):
                    deny()
                for file in args[:paths]:
                    verify_path(file)
                return operation(*args, **kwargs)
            return change

        # Named state paths are redirected before import; these additional I/O checks
        # also catch a hard-coded fallback, including an attempt the business catches.
        with (patch.dict(os.environ), chdir(work), ExitStack() as mutations,
              patch.object(builtins, 'open', checked(builtins.open)),
              patch.object(io, 'open', checked(io.open)), patch.object(os, 'open', open_fd),
              patch.object(socket.socket, '__init__', deny), patch.object(socket, 'getaddrinfo', deny)):
            for name, count in (('rename', 2), ('replace', 2), ('remove', 1), ('unlink', 1),
                                ('mkdir', 1), ('rmdir', 1), ('utime', 1)):
                mutations.enter_context(patch.object(os, name, checked_change(getattr(os, name), count)))
            for name in ('link', 'symlink'):
                mutations.enter_context(patch.object(os, name, deny))
            for key in tuple(os.environ):
                if key.upper().startswith('GF_'):
                    del os.environ[key]
            yield work
            need(not violations, 'unexpected I/O was caught by the business')


@contextmanager
def bind_player(state, live):
    server = ROOT / 'server'
    need(Path(state.__file__) == server / 'state.py' and live == Path.cwd() / 'live'
         and live.is_relative_to(ROOT / '.tmp'), 'foreign state or player binding')

    def runtime_path(source):
        relative = Path(source).relative_to(server)
        need('..' not in relative.parts, 'unsafe runtime path')
        dest = live / relative
        return dest if isinstance(source, Path) else str(dest)

    player = live / 'content/player'
    with (patch.multiple(state, L1_FILE=player / 'l1.json', L1_TMP=player / 'l1.json.tmp',
                         L1_LOG=player / 'l1.changes.log', _runtime_path=runtime_path),
          patch.object(state, 'now', return_value=NOW)):
        yield


def main():
    sys.path.insert(0, str(ROOT / 'tools'))
    from test_isolation import require_isolated_root
    from test_copy_runtime import enter_copy, reject_foreign_modules

    guarded = require_isolated_root(ROOT)
    enter_copy(guarded)
    need(not sys.argv[1:], 'no arguments accepted')
    with synthetic_files(guarded) as tmp:
        live, first, second = tmp / 'live', tmp / 'first', tmp / 'second'
        uid1, uid2 = '9000000', '9000001'
        mail1, mail2 = letter(uid1, 2, '合成单领'), letter(uid2, 3, '合成批领')
        setup_slot(first, uid1, mail1)
        setup_slot(second, uid2, mail2)
        first.rename(live)
        import state

        with bind_player(state, live):
            import event_control
            # Empty synthetic generation store; only the copy's immutable STC pair is read.
            event_control.DATA_DIR = str(live / 'data')
            from handlers_impl import common
            reject_foreign_modules(guarded)
            active = first

            def bind(slot):
                nonlocal active
                # Keep every module's path fixed; swap the complete synthetic data tree.
                if slot != active:
                    live.rename(active)
                    slot.rename(live)
                    active = slot
                common._cache.pop('mails', None)
                common._cache.pop('l1', None)

            def visible(uid):
                return common.dispatch('Index/getMailList', uid, {})

            def check_mail(uid, original, *, paid=False):
                expected = dict(original, if_received='1', if_read='1') if paid else original
                rows = [row for row in visible(uid) if row['id'] == original['id']]
                need(rows == [expected], 'mail list must preserve body, attachments, shape and state')

            def points():
                return common._item_num(state.load(), 45)

            bind(first)
            check_mail(uid1, mail1)
            need(points() == 0, 'mail listing must not grant attachments')
            request = {'mail_with_user_id': '1'}
            result = common.dispatch('Index/getResourceInMail', uid1, request)
            need(result['mail_list']['1']['code'] == '' and points() == 2,
                 'single claim did not grant exactly the attachment')
            common.dispatch('Index/getResourceInMail', uid1, request)
            need(points() == 2, 'single claim retry granted twice')
            bind(second)
            check_mail(uid2, mail2)
            need(points() == 0, 'same mail row ID leaked inventory from the first seed')
            for _ in range(2):
                result = common.dispatch('Index/quickGetResourceInMails', uid2, {})
                need(result['mail_list']['1']['code'] == '' and points() == 3,
                     'bulk claim failed to grant exactly once')
            bind(first)
            check_mail(uid1, mail1, paid=True)
            need(points() == 2, 'cold read lost or mixed first-slot progress')
            bind(second)
            check_mail(uid2, mail2, paid=True)
            need(points() == 3, 'cold read lost or mixed second-slot progress')


if __name__ == '__main__':
    try:
        with redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
            main()
    except BaseException as exc:
        tb = exc.__traceback__
        while tb.tb_next is not None:
            tb = tb.tb_next
        print('SEED_MAIL_ERROR', type(exc).__name__, Path(tb.tb_frame.f_code.co_filename).name, tb.tb_lineno)
        raise SystemExit(2) from None
    print('PASS: synthetic empty-code API list, single/bulk claim, retry, cold disk read, mailbox isolation')
