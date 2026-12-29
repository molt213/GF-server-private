"""Handle-pinned destination directories for the Windows test-copy builder."""
from contextlib import contextmanager
import ctypes
from ctypes import wintypes
import os
import stat

if os.name == 'nt':
    import msvcrt

from test_isolation import IsolationError, linked


@contextmanager
def pinned(path, *, directory=True, delete=False):
    """Open the final component itself and deny other write/delete handles.

    Callers pin ancestors before opening children, so Windows cannot rename
    them or install a reparse point while a descendant path is being used.
    """
    if os.name != 'nt':
        raise IsolationError('the test-copy writer requires Windows directory pinning')
    api = ctypes.WinDLL('kernel32', use_last_error=True)
    open_handle = api.CreateFileW
    open_handle.argtypes = (wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, ctypes.c_void_p,
                            wintypes.DWORD, wintypes.DWORD, wintypes.HANDLE)
    open_handle.restype = wintypes.HANDLE
    close = api.CloseHandle
    close.argtypes = (wintypes.HANDLE,)
    access = 0x80 | (0x10000 if delete else 0)  # FILE_READ_ATTRIBUTES, DELETE
    handle = open_handle(str(path), access, 1, None, 3, 0x02200000, None)
    if handle == ctypes.c_void_p(-1).value:
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        get_info = api.GetFileInformationByHandleEx
        get_info.argtypes = (wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD)
        flags = (wintypes.DWORD * 2)()
        if not get_info(handle, 9, ctypes.byref(flags), ctypes.sizeof(flags)):  # FileAttributeTagInfo
            raise ctypes.WinError(ctypes.get_last_error())
        if flags[0] & stat.FILE_ATTRIBUTE_REPARSE_POINT or bool(flags[0] & stat.FILE_ATTRIBUTE_DIRECTORY) != directory:
            raise IsolationError(f'not a plain destination component: {path}')
        if linked(path.lstat()):
            raise IsolationError(f'linked destination component: {path}')
        yield handle
    finally:
        close(handle)


def mark_delete(handle):
    api = ctypes.WinDLL('kernel32', use_last_error=True)
    delete = api.SetFileInformationByHandle
    delete.argtypes = (wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD)
    flag = wintypes.BOOL(True)
    if not delete(handle, 4, ctypes.byref(flag), ctypes.sizeof(flag)):  # FileDispositionInfo
        raise ctypes.WinError(ctypes.get_last_error())


def timestamp_open_file(file, info):
    """Set timestamps on the exclusively created file, not a reopened path."""
    api = ctypes.WinDLL('kernel32', use_last_error=True)
    set_time = api.SetFileTime
    set_time.argtypes = (wintypes.HANDLE, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p)
    atime = ctypes.c_uint64(info.st_atime_ns // 100 + 116444736000000000)
    mtime = ctypes.c_uint64(info.st_mtime_ns // 100 + 116444736000000000)
    if not set_time(msvcrt.get_osfhandle(file.fileno()), None, ctypes.byref(atime), ctypes.byref(mtime)):
        raise ctypes.WinError(ctypes.get_last_error())


def remove_pinned_tree(path, *, handle=None):
    """Delete actual handles, never follow links or traverse an unpinned parent."""
    if handle is None:
        with pinned(path, delete=True) as owned:
            remove_pinned_tree(path, handle=owned)
        return
    with os.scandir(path) as entries:
        children = [(path / e.name, e.is_dir(follow_symlinks=False)) for e in entries]
    for child, directory in children:
        if directory:
            remove_pinned_tree(child)
        else:
            with pinned(child, directory=False, delete=True) as file_handle:
                mark_delete(file_handle)
    mark_delete(handle)
