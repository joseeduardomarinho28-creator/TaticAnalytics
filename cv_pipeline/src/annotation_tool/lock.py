"""One window per session file: two of them would overwrite each other's marks."""

import hashlib
import os
import sys
import tempfile
from pathlib import Path

if sys.platform == "win32":
    import msvcrt

    def _lock(file):
        file.seek(0)
        msvcrt.locking(file.fileno(), msvcrt.LK_NBLCK, 1)

    def _unlock(file):
        file.seek(0)
        msvcrt.locking(file.fileno(), msvcrt.LK_UNLCK, 1)
else:
    import fcntl

    def _lock(file):
        fcntl.flock(file, fcntl.LOCK_EX | fcntl.LOCK_NB)

    def _unlock(file):
        fcntl.flock(file, fcntl.LOCK_UN)


class SessionLock:
    """Held while a window has the session open. The system drops it if the program dies.

    The lock is an empty file in the temporary folder, so nothing appears next to the session.
    """

    def __init__(self, path):
        self.key = os.path.normcase(Path(path).resolve())
        name = hashlib.sha256(self.key.encode("utf-8", "surrogatepass")).hexdigest()[:32]
        self.file = Path(tempfile.gettempdir(), f"taticanalytics-{name}.lock").open("a+b")  # noqa: SIM115
        try:
            _lock(self.file)
        except OSError as error:
            self.file.close()
            raise ValueError(
                f"A sessão {Path(path).name} já está aberta em outra janela. "
                "Feche a outra janela antes de abrir aqui."
            ) from error

    def covers(self, path):
        return self.key == os.path.normcase(Path(path).resolve())

    def release(self):
        if not self.file.closed:
            _unlock(self.file)
            self.file.close()
