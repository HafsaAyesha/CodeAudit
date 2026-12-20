"""detect-secrets' `scan` command, scanning files one after another.

detect-secrets scans several files through a multiprocessing Pool. A Pool needs POSIX
semaphores (/dev/shm), which serverless hosts such as Vercel do not provide, so the scan
fails there with FileNotFoundError. Run as ``python -m`` in place of ``detect_secrets``, this
module scans the same files with the same settings in one process and prints the same JSON
report. It is started by runner.run_module like any tool, so it is isolated the same way.
"""

import sys

from detect_secrets.core.secrets_collection import SecretsCollection
from detect_secrets.main import main


def _scan_files_in_turn(self: SecretsCollection, *filenames: str, num_processors=None) -> None:
    for filename in filenames:
        self.scan_file(filename)


SecretsCollection.scan_files = _scan_files_in_turn  # type: ignore[method-assign]

if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
