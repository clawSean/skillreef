from __future__ import annotations

import shlex
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
import clawgauge_ssh_netless as wrapper


class NetlessSshWrapperTests(unittest.TestCase):
    def setUp(self) -> None:
        self.argv = [
            "-F",
            "/tmp/ssh-config",
            "-T",
            "-o",
            "RequestTTY=no",
            "openclaw-sandbox",
            "/bin/sh -c 'printf ok'",
        ]

    @mock.patch.object(wrapper.Path, "is_file", return_value=True)
    def test_wraps_only_remote_command(self, _is_file: mock.Mock) -> None:
        actual = wrapper.build_ssh_argv(self.argv)
        self.assertEqual(actual[0], "/usr/bin/ssh")
        self.assertEqual(actual[1:-1], self.argv[:-1])
        self.assertEqual(actual[-1], wrapper.REMOTE_PREFIX + shlex.quote(self.argv[-1]))

    @mock.patch.object(wrapper.Path, "is_file", return_value=True)
    def test_shell_metacharacters_remain_one_quoted_payload(self, _is_file: mock.Mock) -> None:
        attack = "printf ok; touch /tmp/escape"
        actual = wrapper.build_ssh_argv([*self.argv[:-1], attack])
        self.assertEqual(actual[-1], wrapper.REMOTE_PREFIX + shlex.quote(attack))

    @mock.patch.object(wrapper.Path, "is_file", return_value=True)
    def test_accepts_forced_tty_shape(self, _is_file: mock.Mock) -> None:
        argv = ["-F", "/tmp/ssh-config", "-tt", "-o", "RequestTTY=force", "openclaw-sandbox", "id -u"]
        self.assertIn("unshare", wrapper.build_ssh_argv(argv)[-1])

    @mock.patch.object(wrapper.Path, "is_file", return_value=True)
    def test_rejects_incomplete_or_implicit_invocation(self, _is_file: mock.Mock) -> None:
        for argv in (
            ["openclaw-sandbox"],
            ["-T", "openclaw-sandbox", "id"],
            ["-F", "/tmp/config", "openclaw-sandbox", "id"],
            ["-F", "/tmp/config", "-T", "-o", "RequestTTY=no", "host", ""],
        ):
            with self.subTest(argv=argv), self.assertRaises(wrapper.WrapperError):
                wrapper.build_ssh_argv(argv)


if __name__ == "__main__":
    unittest.main()
