import os
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from .. import usum_patcher


class TestPyctrImports(unittest.TestCase):
    def test_unreadable_installed_packages_get_permission_fix(self) -> None:
        # Mirrors an elevated `pip --target` install: pyctr/__init__.py is visible
        # but the folder cannot be listed, so `pyctr.type` is "not found".
        with tempfile.TemporaryDirectory() as root:
            library = Path(root) / "lib"
            for name in ("pyctr", "Cryptodome", "worlds"):
                (library / name).mkdir(parents=True)
            (library / "library.zip").write_bytes(b"")
            (library / "six.py").write_text("", encoding="utf-8")
            locked = {str(library / "pyctr"), str(library / "Cryptodome"), str(library / "six.py")}
            real_listdir = os.listdir
            real_open = open

            def listdir(path="."):
                if str(path) in locked:
                    raise PermissionError(13, "Access is denied", str(path))
                return real_listdir(path)

            def locked_open(path, *args, **kwargs):
                if str(path) in locked:
                    raise PermissionError(13, "Access is denied", str(path))
                return real_open(path, *args, **kwargs)

            error = ModuleNotFoundError("No module named 'pyctr.type'")
            with patch.object(sys, "executable", str(Path(root) / "ArchipelagoLauncher.exe")), \
                    patch.object(sys, "path", []), patch.object(usum_patcher.os, "listdir", listdir), \
                    patch.object(usum_patcher, "open", locked_open, create=True), \
                    patch("builtins.__import__", side_effect=error):
                with self.assertRaises(usum_patcher.PatcherError) as raised:
                    usum_patcher._require_pyctr()

        message = str(raised.exception)
        expected = ", ".join(f"'{library / name}'" for name in ("Cryptodome", "pyctr", "six.py"))
        self.assertIn(f"foreach ($p in {expected}) {{ icacls $p /reset /T /C /Q }}", message)
        self.assertNotIn(str(library / "worlds"), message)
        self.assertNotIn("library.zip", message)
        self.assertIn("ModuleNotFoundError: No module named 'pyctr.type'", message)

    def test_non_import_error_becomes_patcher_error(self) -> None:
        error = PermissionError(13, "Access is denied")
        with patch.object(sys, "path", []), patch("builtins.__import__", side_effect=error):
            with self.assertRaises(usum_patcher.PatcherError) as raised:
                usum_patcher._require_pyctr()
        self.assertIn("PermissionError", str(raised.exception))
    def test_adds_executable_library_path_before_importing(self) -> None:
        library_path = str(Path(sys.executable).parent / "lib")
        reader = object()

        def import_reader(name, *args, **kwargs):
            self.assertIn(library_path, sys.path)
            return SimpleNamespace(CCIReader=reader, CIAReader=reader, NCCHReader=reader)

        for present in (False, True):
            with self.subTest(present=present):
                paths = [library_path] if present else []
                with patch.object(sys, "path", paths), patch("builtins.__import__", side_effect=import_reader):
                    self.assertEqual(usum_patcher._require_pyctr(), (reader, reader, reader))
                self.assertEqual(paths.count(library_path), 1)

    def test_import_failure_reports_exception_and_runtime(self) -> None:
        error = ModuleNotFoundError("No module named 'Cryptodome.Cipher'")
        paths = []
        with patch.object(sys, "path", paths), patch("builtins.__import__", side_effect=error):
            with self.assertRaises(usum_patcher.PatcherError) as raised:
                usum_patcher._require_pyctr()
        message = str(raised.exception)
        self.assertIn(f"{type(error).__name__}: {error}", message)
        self.assertIn(f"sys.executable: {sys.executable}", message)
        self.assertIn(f"sys.path: {paths!r}", message)
        self.assertIs(raised.exception.__cause__, error)
