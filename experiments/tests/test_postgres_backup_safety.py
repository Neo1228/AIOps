import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parents[2] / "infra/postgres/backup"


class PostgresBackupSafetyTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.bin = self.root / "bin"
        self.bin.mkdir()
        self.backups = self.root / "backups"
        self.backups.mkdir()
        self.env = os.environ | {
            "PATH": f"{self.bin}:{os.environ['PATH']}",
            "BACKUP_DIR": str(self.backups),
            "BACKUP_DATABASES": "chat",
            "AGE_PUBLIC_KEY": "test-key",
            "AGE_IDENTITY_FILE": str(self.root / "missing-key"),
            "TEST_ROOT": str(self.root),
            "EPOCHREALTIME": "0",
        }
        if shutil.which("flock") is None:
            self.command(
                "flock",
                f"""exec "{sys.executable}" -c '
import fcntl, sys
try:
    fcntl.flock(int(sys.argv[2]), fcntl.LOCK_EX | fcntl.LOCK_NB)
except OSError:
    sys.exit(1)
' "$@"
""",
            )

    def command(self, name, body):
        path = self.bin / name
        path.write_text("#!/bin/sh\nset -eu\n" + body + "\n")
        path.chmod(0o755)

    def run_script(self, script):
        return subprocess.run(
            ["bash", str(SCRIPTS / script)], env=self.env, capture_output=True, text=True, timeout=15
        )

    def test_failed_createdb_never_drops_existing_database(self):
        backup = self.backups / "20260101T000000Z"
        backup.mkdir()
        (backup / "chat.dump").write_text("archive")
        self.command("createdb", 'printf "%s\\n" "$*" >> "$TEST_ROOT/created"; exit 1')
        self.command("dropdb", 'printf "%s\\n" "$*" >> "$TEST_ROOT/dropped"')
        first = self.run_script("restore-check.sh")
        second = self.run_script("restore-check.sh")
        self.assertNotEqual(first.returncode, 0)
        self.assertNotEqual(second.returncode, 0)
        self.assertFalse((self.root / "dropped").exists())
        names = [line.split()[-1] for line in (self.root / "created").read_text().splitlines()]
        self.assertEqual(len(set(names)), 2)

    def test_restore_failure_drops_only_successfully_created_database(self):
        backup = self.backups / "20260101T000000Z"
        backup.mkdir()
        (backup / "chat.dump").write_text("archive")
        self.command("createdb", 'printf "%s\\n" "$*" > "$TEST_ROOT/created"')
        self.command("dropdb", 'printf "%s\\n" "$*" > "$TEST_ROOT/dropped"')
        self.command("pg_restore", "exit 1")
        result = self.run_script("restore-check.sh")
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(
            (self.root / "created").read_text().split()[-1], (self.root / "dropped").read_text().split()[-1]
        )

    def test_failed_decryption_removes_only_owned_plaintext(self):
        backup = self.backups / "20260101T000000Z"
        backup.mkdir()
        (backup / "chat.dump.age").write_text("encrypted")
        self.command(
            "age",
            'while [ "$1" != "-o" ]; do shift; done; printf "%s" "$2" > "$TEST_ROOT/plain_path"; '
            'printf plaintext > "$2"; exit 1',
        )
        result = self.run_script("restore-check.sh")
        self.assertNotEqual(result.returncode, 0)
        self.assertFalse(Path((self.root / "plain_path").read_text()).exists())
        self.assertTrue((backup / "chat.dump.age").exists())

    def test_legacy_archive_in_tmp_is_never_removed(self):
        backup = self.backups / "20260101T000000Z"
        backup.mkdir()
        archive = backup / "chat.dump"
        archive.write_text("archive")
        self.command("createdb", "exit 1")
        result = self.run_script("restore-check.sh")
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(archive.read_text(), "archive")

    def test_backup_never_prunes_existing_backups(self):
        previous = self.backups / "20250101T000000Z"
        previous.mkdir()
        (previous / "sentinel").write_text("preserve")
        self.env["BACKUP_KEEP"] = "1"
        self.command("pg_dump", "printf archive")
        self.command("age", 'while [ "$1" != "-o" ]; do shift; done; cat > "$2"')
        self.command("sync", ":")
        result = self.run_script("backup.sh")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual((previous / "sentinel").read_text(), "preserve")

    def test_concurrent_backup_cannot_remove_active_or_abandoned_staging(self):
        stale = self.backups / ".tmp-other-owner"
        stale.mkdir()
        (stale / "sentinel").write_text("preserve")
        self.command(
            "pg_dump",
            'touch "$TEST_ROOT/started"; while [ ! -f "$TEST_ROOT/release" ]; do sleep 0.05; done; printf archive',
        )
        self.command("age", 'while [ "$1" != "-o" ]; do shift; done; cat > "$2"')
        self.command("sync", ":")
        first = subprocess.Popen(
            ["bash", str(SCRIPTS / "backup.sh")],
            env=self.env,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        )
        try:
            deadline = time.monotonic() + 10
            while not (self.root / "started").exists() and time.monotonic() < deadline:
                time.sleep(0.02)
            self.assertTrue((self.root / "started").exists())
            active = set(self.backups.glob(".tmp-*")) - {stale}
            self.assertEqual(len(active), 1)
            second = self.run_script("backup.sh")
            self.assertNotEqual(second.returncode, 0)
            self.assertTrue(next(iter(active)).is_dir())
            self.assertTrue((stale / "sentinel").exists())
        finally:
            (self.root / "release").touch()
            stdout, stderr = first.communicate(timeout=15)
        self.assertEqual(first.returncode, 0, (stdout, stderr))
        self.assertTrue((stale / "sentinel").exists())
        self.assertTrue((self.backups / ".backup.flock").is_file())

    def test_backup_failure_cleans_only_own_staging_and_lock(self):
        stale = self.backups / ".tmp-other-owner"
        stale.mkdir()
        self.command("pg_dump", "exit 1")
        self.command("age", 'while [ "$1" != "-o" ]; do shift; done; cat > "$2"')
        result = self.run_script("backup.sh")
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(list(self.backups.glob(".tmp-*")), [stale])
        self.assertTrue((self.backups / ".backup.flock").is_file())

    def test_sigkill_releases_lock_without_removing_abandoned_staging(self):
        legacy_lock = self.backups / ".backup.lock"
        legacy_lock.mkdir()
        self.command(
            "pg_dump",
            'if [ ! -f "$TEST_ROOT/started" ]; then touch "$TEST_ROOT/started"; '
            'while [ ! -f "$TEST_ROOT/release" ]; do sleep 0.05; done; fi; printf archive',
        )
        self.command("age", 'while [ "$1" != "-o" ]; do shift; done; cat > "$2"')
        self.command("sync", ":")
        first = subprocess.Popen(
            ["bash", str(SCRIPTS / "backup.sh")],
            env=self.env,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        try:
            deadline = time.monotonic() + 10
            while not (self.root / "started").exists() and time.monotonic() < deadline:
                time.sleep(0.02)
            self.assertTrue((self.root / "started").exists())
            abandoned = list(self.backups.glob(".tmp-*"))
            self.assertEqual(len(abandoned), 1)
            first.kill()
            first.wait(timeout=5)
            second = self.run_script("backup.sh")
            self.assertEqual(second.returncode, 0, second.stderr)
            self.assertTrue(abandoned[0].is_dir())
            self.assertTrue(legacy_lock.is_dir())
        finally:
            (self.root / "release").touch()
            if first.poll() is None:
                first.kill()
            first.wait(timeout=5)

    def test_lock_failure_never_starts_backup(self):
        self.command("flock", "exit 1")
        self.command("pg_dump", 'touch "$TEST_ROOT/started"')
        result = self.run_script("backup.sh")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("cannot acquire set lock", result.stderr)
        self.assertFalse((self.root / "started").exists())
        self.assertEqual(list(self.backups.glob(".tmp-*")), [])

    def test_existing_backup_is_not_overwritten(self):
        timestamp = "20260101T000000Z"
        backup = self.backups / timestamp
        backup.mkdir()
        (backup / "sentinel").write_text("preserve")
        self.command("date", f'printf "%s\\n" "{timestamp}"')
        self.command("pg_dump", "printf archive")
        self.command("age", 'while [ "$1" != "-o" ]; do shift; done; cat > "$2"')
        self.command("sync", ":")
        result = self.run_script("backup.sh")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("backup already exists", result.stderr)
        self.assertEqual((backup / "sentinel").read_text(), "preserve")
        self.assertEqual(list(self.backups.glob(".tmp-*")), [])


if __name__ == "__main__":
    unittest.main()
