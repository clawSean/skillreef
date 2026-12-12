from __future__ import annotations

import base64
import hashlib
import json
import os
import socket
import stat
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
import clawgauge_containment_remote as remote
import clawgauge_ssh_contained as wrapper


class ExportTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.source = self.root / "source"
        self.source.mkdir()
        self.target = self.root / "target"
        self.target.mkdir()

    def test_detached_copy_and_source_mutation_does_not_change_export(self) -> None:
        (self.source / "nested").mkdir()
        source = self.source / "nested/result.txt"
        source.write_bytes(b"valid\n")
        rows = remote.safe_export(self.source, self.target, ["nested/result.txt"])
        destination = self.target / "nested/result.txt"
        self.assertEqual(rows[0]["sha256"], hashlib.sha256(b"valid\n").hexdigest())
        self.assertNotEqual(rows[0]["source_inode"], rows[0]["export_inode"])
        self.assertEqual(destination.stat().st_nlink, 1)
        self.assertEqual(stat.S_IMODE(destination.stat().st_mode), 0o444)
        source.write_bytes(b"tampered")
        self.assertEqual(destination.read_bytes(), b"valid\n")

    def test_rejects_path_tricks_and_reserved_content(self) -> None:
        (self.source / "ordinary.txt").write_text("ok")
        for entry in ("", "/etc/passwd", "../outside", "a/../ordinary.txt",
                      "a//ordinary.txt", "a/./ordinary.txt", ".git/config",
                      "node_modules/pkg", "manifest.json", "a\\b"):
            with self.subTest(entry=entry), self.assertRaises(remote.Blocked):
                remote.safe_export(self.source, self.target, [entry])
        with self.assertRaises(remote.Blocked):
            remote.safe_export(self.source, self.target, ["ordinary.txt", "ordinary.txt"])

    def test_rejects_symlink_hardlink_and_special_file_without_hanging(self) -> None:
        (self.source / "regular").write_text("ok")
        (self.source / "link").symlink_to("regular")
        os.link(self.source / "regular", self.source / "hardlink")
        os.mkfifo(self.source / "fifo")
        sock = socket.socket(socket.AF_UNIX)
        try:
            sock.bind(str(self.source / "socket"))
            for entry in ("link", "hardlink", "fifo", "socket"):
                with self.subTest(entry=entry), self.assertRaises((remote.Blocked, OSError)):
                    remote.safe_export(self.source, self.target, [entry])
        finally:
            sock.close()

    def test_rejects_symlinked_parent_directory(self) -> None:
        outside = self.root / "outside"
        outside.mkdir()
        (outside / "secret").write_text("hidden")
        (self.source / "hop").symlink_to(outside, target_is_directory=True)
        with self.assertRaises((remote.Blocked, OSError)):
            remote.safe_export(self.source, self.target, ["hop/secret"])

    def test_manifest_detects_content_and_extra_symlink_drift(self) -> None:
        (self.source / "answer.txt").write_text("answer")
        files = self.target / "files"
        files.mkdir()
        rows = remote.safe_export(self.source, files, ["answer.txt"])
        manifest = {"schema": remote.SCHEMA, "cell": "a" * 32,
                    "export_id": "b" * 16, "files": rows,
                    "export_record_sha256": remote.sha(remote.canonical(rows)),
                    "candidate_export_sha256": remote.sha(remote.canonical({"answer.txt": rows[0]["sha256"]}))}
        (self.target / "manifest.json").write_bytes(remote.canonical(manifest))
        self.assertEqual(remote.validate_export(self.target), manifest)
        import v2_controller
        self.assertEqual(manifest["candidate_export_sha256"],
                         v2_controller.digest({"answer.txt": rows[0]["sha256"]}))
        (files / "answer.txt").chmod(0o600)
        (files / "answer.txt").write_text("changed")
        with self.assertRaises(remote.Blocked):
            remote.validate_export(self.target)
        (files / "answer.txt").write_text("answer")
        (files / "extra").symlink_to("answer.txt")
        with self.assertRaises(remote.Blocked):
            remote.validate_export(self.target)


class ReceiptAndContractTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.parent = Path(self.temp.name) / "parent"
        self.parent.mkdir(mode=0o700)
        self.cell = "c" * 32
        self.base = self.parent / self.cell
        self.base.mkdir(mode=0o700)
        remote.init_key(self.parent)

    def test_hmac_chain_audit_rejects_tamper(self) -> None:
        remote.append_event(self.base, "create", {"seed": "x"})
        remote.append_event(self.base, "destroy_complete", {
            "method": "pid-namespace-init-sigkill", "members_after": []})
        rows = [json.loads(line) for line in (self.base / "events.jsonl").read_text().splitlines()]
        receipts = self.parent / "receipts"
        receipts.mkdir(mode=0o700)
        receipt = {"schema": remote.SCHEMA, "cell": self.cell,
                   "cleanup": "pid-namespace-empty", "events": rows,
                   "chain_tip": rows[-1]["digest"]}
        path = receipts / f"{self.cell}.json"
        path.write_bytes(remote.canonical(receipt))
        path.chmod(0o600)
        self.assertTrue(remote.audit(self.parent, self.cell)["valid"])
        receipt["events"][0]["details"]["seed"] = "forged"
        path.write_bytes(remote.canonical(receipt))
        with self.assertRaises(remote.Blocked):
            remote.audit(self.parent, self.cell)

    def test_identity_and_command_input_fail_closed(self) -> None:
        for cell in ("../escape", "A" * 32, "a" * 31, "a" * 33):
            with self.subTest(cell=cell), self.assertRaises(remote.Blocked):
                remote.safe_id(cell)
        for raw in ("", "%%%", base64.b64encode(b"\x00").decode()):
            with self.subTest(raw=raw), self.assertRaises(remote.Blocked):
                remote.parse_command(raw)
        self.assertEqual(remote.parse_command(base64.b64encode(b"printf ok").decode()), "printf ok")

    def test_preflight_reports_real_capability_not_assumed_cgroup(self) -> None:
        result = remote.preflight()
        self.assertIn(result["resource_strategy"], ("RLIMIT-fallback", "cgroup-delegation-needs-implementation"))
        self.assertEqual(result["limits"]["file_bytes"], 32 * 1024 * 1024)
        self.assertFalse(result["aggregate_cell_quotas_enforced"])
        self.assertEqual(result["cleanup_strategy"],
                         "kill PID-namespace init and require empty namespace")

    def test_parent_rejects_traversal_and_symlinked_ancestor(self) -> None:
        real = self.root = Path(self.temp.name) / "real"
        real.mkdir(mode=0o700)
        traversal = real / "child" / ".."
        with self.assertRaises(remote.Blocked):
            remote.secure_parent(traversal, create=True)
        link = Path(self.temp.name) / "link"
        link.symlink_to(real, target_is_directory=True)
        with self.assertRaises(remote.Blocked):
            remote.secure_parent(link / "child", create=True)


class SshWrapperTests(unittest.TestCase):
    def setUp(self) -> None:
        self.argv = ["-F", "/dev/null", "-T", "-p", "22", "-i", wrapper.IDENTITY,
                     "-o", "IdentitiesOnly=yes", "-o", f"UserKnownHostsFile={wrapper.KNOWN_HOSTS}",
                     "-o", "StrictHostKeyChecking=yes", "-o", "UpdateHostKeys=no",
                     "-o", "BatchMode=yes", "-o", "ClearAllForwardings=yes",
                     "-o", "ControlMaster=no",
                     wrapper.TARGET, "printf hello; true"]

    @mock.patch.object(wrapper.Path, "is_file", return_value=True)
    def test_preserves_ssh_options_and_encodes_exact_remote_command(self, _exists: mock.Mock) -> None:
        wrapped = wrapper.build_ssh_argv(self.argv, "a" * 32)
        self.assertEqual(wrapped[0], "/usr/bin/ssh")
        self.assertEqual(wrapped[1:-1], self.argv[:-1])
        parts = __import__("shlex").split(wrapped[-1])
        self.assertEqual(parts[:4], ["/usr/bin/python3", "-I", wrapper.REMOTE_HELPER, "exec"])
        self.assertEqual(parts[parts.index("--cell") + 1], "a" * 32)
        self.assertEqual(base64.b64decode(parts[parts.index("--command-b64") + 1]).decode(), self.argv[-1])

    @mock.patch.object(wrapper.Path, "is_file", return_value=True)
    def test_blocks_unbound_wrong_target_or_weakened_ssh(self, _exists: mock.Mock) -> None:
        bad = [
            (self.argv, None),
            (self.argv, "not-a-cell"),
            ([*self.argv[:-2], "evil@host", self.argv[-1]], "a" * 32),
            ([*self.argv[:-1], ""], "a" * 32),
            (["-F", "/tmp/config", *self.argv[2:]], "a" * 32),
            ([x for x in self.argv if x != "StrictHostKeyChecking=yes"], "a" * 32),
            ([x for x in self.argv if x != "ClearAllForwardings=yes"], "a" * 32),
            ([*self.argv[:-2], "-o", "ProxyCommand=sh -c evil", *self.argv[-2:]], "a" * 32),
            ([*self.argv[:-2], "-R", "9999:localhost:22", *self.argv[-2:]], "a" * 32),
            ([*self.argv[:-2], "-o", "ControlMaster=no", *self.argv[-2:]], "a" * 32),
            ([*self.argv[:-2], "-o", "RequestTTY=force", *self.argv[-2:]], "a" * 32),
        ]
        for argv, cell in bad:
            with self.subTest(argv=argv, cell=cell), self.assertRaises(wrapper.WrapperError):
                wrapper.build_ssh_argv(argv, cell)

    @mock.patch.object(wrapper.os, "execve")
    @mock.patch.object(wrapper, "build_ssh_argv", return_value=["/usr/bin/ssh", "safe"])
    def test_main_consumes_cell_binding_before_exec(self, _build: mock.Mock,
                                                    execve: mock.Mock) -> None:
        with mock.patch.object(sys, "argv", ["clawgauge-ssh-cell"]), \
                mock.patch.dict(os.environ, {"CLAWGAUGE_CELL_ID": "a" * 32}, clear=False), \
                self.assertRaises(AssertionError):
            wrapper.main()
        environment = execve.call_args.args[2]
        self.assertNotIn("CLAWGAUGE_CELL_ID", environment)


if __name__ == "__main__":
    unittest.main()
