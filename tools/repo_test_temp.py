"""Keep verifier scratch files and child process temporary paths in this checkout."""
import os
import tempfile
from contextlib import contextmanager
from pathlib import Path


@contextmanager
def repo_test_temp(root):
    scratch = (Path(root).resolve() / ".tmp")
    scratch.mkdir(parents=True, exist_ok=True)
    # Fail closed rather than follow a symlink/junction outside the checkout.
    if scratch.resolve() != scratch:
        raise RuntimeError(f"test scratch directory is redirected: {scratch}")
    path = str(scratch)
    before_java = os.environ.get("JAVA_TOOL_OPTIONS", "")
    env = {key: path for key in ("TMP", "TEMP", "TMPDIR")}
    env["JAVA_TOOL_OPTIONS"] = (before_java + f' "-Djava.io.tmpdir={path}"').strip()
    old_env = {key: os.environ.get(key) for key in env}
    old_tempdir = tempfile.tempdir  # may already have cached a system path
    try:
        os.environ.update(env)
        tempfile.tempdir = path
        yield scratch
    finally:
        tempfile.tempdir = old_tempdir
        for key, value in old_env.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value
