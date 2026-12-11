"""Disk-full/EIO fault injection for the immutable-install durable writer.

T-H1 inventory section 8 (T3, LACOS-ENOSPC-SWEEP) required ENOSPC/EIO
injection at the durable write points of the LacOS executors. The
slot-transaction leg landed on lacos/enospc-sweep-20261201; this module
covers the remaining immutable-install leg at function-boundary level:
``executor._atomic_write`` must refuse the write (never report success),
preserve the previously committed document byte-for-byte, and leave no
staged temporary file behind when the file write, the file fsync, or the
rename fails with ENOSPC or EIO.

Host-runnable only: every byte is synthetic under a TemporaryDirectory.
No VM, guest, installer, or host deployment state is touched. The
directory-fsync leg stays NOT_RUN on Windows (executor._fsync_dir is a
no-op there by design); POSIX CI exercises it.
"""
from __future__ import annotations

import errno
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import canopy_features.immutable_install.executor as executor_module


class _FailingWriter:
    """File proxy that injects one OS error at the real write call."""

    def __init__(self, handle, error):
        self._handle = handle
        self._error = error

    def __enter__(self):
        self._handle.__enter__()
        return self

    def __exit__(self, *args):
        return self._handle.__exit__(*args)

    def write(self, payload):
        raise self._error

    def __getattr__(self, name):
        return getattr(self._handle, name)


class ImmutableInstallDiskFullTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.target = self.root / "durable.json"
        self.target.write_bytes(b"old-document")

    def assert_preserved_without_leftovers(self):
        self.assertEqual(self.target.read_bytes(), b"old-document")
        self.assertEqual(sorted(p.name for p in self.root.iterdir()),
                         ["durable.json"])

    def test_success_replaces_old_document(self):
        executor_module._atomic_write(self.target, b"new-document")
        self.assertEqual(self.target.read_bytes(), b"new-document")
        self.assertEqual(sorted(p.name for p in self.root.iterdir()),
                         ["durable.json"])

    def test_write_enospc_and_eio_preserve_old_document(self):
        original_fdopen = executor_module.os.fdopen
        for error_number in (errno.ENOSPC, errno.EIO):
            with self.subTest(error=error_number, boundary="write"):
                error = OSError(error_number, os.strerror(error_number))

                def injected_fdopen(descriptor, mode):
                    return _FailingWriter(
                        original_fdopen(descriptor, mode), error)

                with mock.patch.object(executor_module.os, "fdopen",
                                        injected_fdopen):
                    with self.assertRaises(
                            executor_module.ImmutableInstallError) as caught:
                        executor_module._atomic_write(
                            self.target, b"new-document")
                self.assertEqual(caught.exception.reason, "unsafe-root")
                self.assertIsInstance(caught.exception.__cause__, OSError)
                self.assertEqual(caught.exception.__cause__.errno,
                                 error_number)
                self.assert_preserved_without_leftovers()

    def test_fsync_and_replace_enospc_and_eio_preserve_old_document(self):
        for error_number in (errno.ENOSPC, errno.EIO):
            for boundary in ("file_fsync", "replace"):
                with self.subTest(error=error_number, boundary=boundary):
                    error = OSError(error_number,
                                    os.strerror(error_number))
                    if boundary == "file_fsync":
                        patcher = mock.patch.object(
                            executor_module.os, "fsync", side_effect=error)
                    else:
                        patcher = mock.patch.object(
                            executor_module.os, "replace", side_effect=error)
                    with patcher, self.assertRaises(
                            executor_module.ImmutableInstallError) as caught:
                        executor_module._atomic_write(
                            self.target, b"new-document")
                    self.assertEqual(caught.exception.reason, "unsafe-root")
                    self.assertIsInstance(caught.exception.__cause__, OSError)
                    self.assertEqual(caught.exception.__cause__.errno,
                                     error_number)
                    self.assert_preserved_without_leftovers()


if __name__ == "__main__":
    unittest.main()
