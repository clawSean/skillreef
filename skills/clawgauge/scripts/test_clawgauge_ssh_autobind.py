from __future__ import annotations

import concurrent.futures
import json
import os
import shlex
import stat
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
import clawgauge_containment_remote as remote
import clawgauge_ssh_autobind as adapter

FIXTURE = json.loads((Path(__file__).parent / "fixtures/openclaw_ssh_2026_9_6_shapes.json").read_text())
ROOT = FIXTURE["root"]
OTHER = "/work/crabbox/openclaw-sandboxes/openclaw-ssh-agent-clawgauge-other-abcdef12"


class AutobindTests(unittest.TestCase):
    def test_actual_installed_backend_shapes(self) -> None:
        for key, kind in (("check", "check"), ("stageCommand", "stage"),
                          ("upload", "upload"), ("publish", "publish"),
                          ("workdir", "workdir"), ("file", "file"),
                          ("execStage", "exec-stage"), ("stageCleanup", "stage-cleanup"),
                          ("remove", "remove")):
            with self.subTest(key=key):
                op, root, _ = adapter.classify(FIXTURE[key],
                    stdin=FIXTURE["execScript"].encode() if key == "execStage" else None)
                self.assertEqual((op, root), (kind, ROOT))
        self.assertEqual(adapter.cell_id(ROOT), remote.openclaw_cell_id(ROOT))
        translated = shlex.split(adapter.contained_upload_command(FIXTURE["upload"]))
        self.assertIn("tar --no-same-owner --no-same-permissions -xf - -C", translated[2])

    def test_installed_openclaw_bridge_rejects_sibling_paths(self) -> None:
        script = """import { s as make } from '~/.npm-global/lib/node_modules/openclaw/dist/ssh-backend-C3CX533L.mjs';
const root=process.argv[1], other=process.argv[2];
const bridge=make({sandbox:{workspaceDir:'/tmp/cg-host-workspace',agentWorkspaceDir:'/tmp/cg-host-workspace',workspaceAccess:'rw'},runtime:{remoteWorkspaceDir:root+'/workspace',remoteAgentWorkspaceDir:root+'/agent'}});
if(bridge.resolvePath({filePath:root+'/workspace/seed.txt'}).containerPath!==root+'/workspace/seed.txt')process.exit(2);
for(const path of [other+'/workspace/secret',root+'/workspace/../../'+other.split('/').at(-1)+'/workspace/secret']){
  try{bridge.resolvePath({filePath:path});process.exit(3)}catch(error){if(!String(error).includes('escapes allowed mounts'))throw error}
}
"""
        result = subprocess.run(["node", "--input-type=module", "-e", script, ROOT, OTHER],
                                capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_missing_backend_is_explicit_compatibility_hold(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            with mock.patch.object(adapter, "BACKEND", Path(temp) / "absent.mjs"):
                with self.assertRaisesRegex(adapter.Blocked, "requalification required"):
                    adapter.require_pinned_backend()

    def test_runtime_roots_are_exact_not_substrings(self) -> None:
        bad = ("", "/tmp/" + ROOT, ROOT + "/workspace", ROOT + "/../x",
               ROOT + "-extra", ROOT.upper(), ROOT + "/", OTHER + "/workspace")
        for value in bad:
            with self.subTest(value=value), self.assertRaises((adapter.Blocked, remote.Blocked)):
                adapter.runtime_root(value)
        for value in (ROOT + "/../" + ROOT.rsplit("/", 1)[-1],
                      ROOT + "//workspace", ROOT + "/workspace/../../other",
                      ROOT + "/workspace\\else"):
            with self.subTest(value=value), self.assertRaises(adapter.Blocked):
                adapter.scoped_path(value)

    def test_cross_root_file_and_upload_are_blocked(self) -> None:
        args = shlex.split(FIXTURE["file"])
        with self.assertRaises(adapter.Blocked):
            adapter.classify(shlex.join(args + [OTHER + "/workspace/secret"]))
        args = shlex.split(FIXTURE["upload"])
        args[-1] = OTHER + ".bootstrap-11111111-2222-4333-8444-555555555555"
        with self.assertRaises(adapter.Blocked):
            adapter.classify(shlex.join(args))

    def test_file_bridge_requires_exact_installed_script(self) -> None:
        args = shlex.split(FIXTURE["file"])
        self.assertEqual(adapter.digest(args[2].encode()), adapter.SCRIPT_SHA["fs-exists"])
        for script in ("printf UNPINNED >&2", args[2] + "\ntrue",
                       args[2].replace('printf "1\\n"', 'printf "2\\n"'),
                       "set -eu\n" + args[2]):
            with self.subTest(script=script), self.assertRaises(adapter.Blocked):
                adapter.classify(shlex.join(["/bin/sh", "-c", script,
                                              "openclaw-sandbox-fs", ROOT + "/workspace/a"]))
        with self.assertRaises(adapter.Blocked):
            adapter.classify(shlex.join(["/bin/bash", "-c", args[2],
                                          "openclaw-sandbox-fs", ROOT + "/workspace/a"]))
        with self.assertRaises(adapter.Blocked):
            adapter.classify(shlex.join(["/bin/sh", "-c", args[2],
                                          "openclaw-sandbox-fs", ROOT + "/workspace/a", "extra"]))

    def test_candidate_text_cannot_choose_scope(self) -> None:
        stage = FIXTURE["execScript"].replace("printf proof-ok", "printf '" + OTHER + "' && printf proof-ok")
        self.assertEqual(adapter.root_from_exec_script(stage.encode(), FIXTURE["execDir"]), ROOT)
        # A candidate-provided substring cannot change the trusted leading cd.
        malicious = FIXTURE["execScript"].replace("printf proof-ok", "printf " + OTHER + "\ntrue")
        self.assertEqual(adapter.root_from_exec_script(malicious.encode(), FIXTURE["execDir"]), ROOT)
        with self.assertRaises(adapter.Blocked):
            adapter.classify(shlex.join(["/bin/sh", "-c", "printf '" + ROOT + "'", "openclaw-sandbox-fs"]))
        for bad in ("cd '" + ROOT + "/workspace/../../other' && true",
                    "printf '" + ROOT + "' && true"):
            line = "exec " + shlex.join(["/bin/sh", "-c", bad])
            forged = "\n".join(adapter.top_level_lines(FIXTURE["execScript"])[:-2] + [line, ""])
            with self.assertRaises(adapter.Blocked):
                adapter.root_from_exec_script(forged.encode(), FIXTURE["execDir"])

    def test_exec_continuation_map_is_exact_and_stale_fails_closed(self) -> None:
        with tempfile.TemporaryDirectory() as temp, mock.patch.object(adapter, "MAP_ROOT", Path(temp) / "maps"):
            d = FIXTURE["execDir"]
            with self.assertRaises(adapter.Blocked):
                adapter.classify(FIXTURE["execRun"])
            adapter.store_map(d, ROOT)
            self.assertEqual(adapter.classify(FIXTURE["execRun"]), ("exec-run", ROOT, d))
            self.assertEqual(adapter.classify(FIXTURE["execCleanup"]), ("exec-cleanup", ROOT, d))
            path = adapter._map_file(d)
            record = json.loads(path.read_text())
            record["runtime_root"] = OTHER
            path.write_text(json.dumps(record))
            with self.assertRaises(adapter.Blocked):
                adapter.classify(FIXTURE["execRun"])
            record["runtime_root"] = ROOT
            path.write_text(json.dumps(record))
            os.utime(path, (1, 1))
            with self.assertRaises(adapter.Blocked):
                adapter.classify(FIXTURE["execRun"])

    def test_exact_generated_config_and_flags_only(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            directory = Path(temp) / "openclaw-sandbox-ssh-test"
            directory.mkdir(mode=0o700)
            config = directory / "config"
            body = ("Host openclaw-sandbox\n  HostName 192.168.64.2\n  Port 22\n"
                    "  BatchMode yes\n  ConnectTimeout 5\n  ServerAliveInterval 15\n"
                    "  ServerAliveCountMax 3\n  StrictHostKeyChecking yes\n"
                    "  UpdateHostKeys no\n  User crabbox\n"
                    f"  UserKnownHostsFile {adapter.KNOWN_HOSTS}\n"
                    f'  IdentityFile "{adapter.IDENTITY}"\n  IdentitiesOnly yes\n')
            config.write_text(body)
            config.chmod(0o600)
            argv = ["-F", str(config), "-T", "-o", "RequestTTY=no", "openclaw-sandbox", FIXTURE["check"]]
            # Transport-shape unit test is independent of installed runtime drift.
            with mock.patch.object(adapter, "require_pinned_backend"):
                self.assertEqual(adapter.parse_argv(argv), (False, FIXTURE["check"]))
            for mutation in (lambda x: x.replace("StrictHostKeyChecking yes", "StrictHostKeyChecking no"),
                             lambda x: x + "  ProxyCommand evil\n",
                             lambda x: x.replace("HostName 192.168.64.2", "HostName attacker")):
                config.write_text(mutation(body))
                with self.assertRaises(adapter.Blocked):
                    adapter.parse_argv(argv)
            config.write_text(body)
            for altered in (argv[:3] + ["-o", "RequestTTY=force"] + argv[5:],
                            argv[:5] + ["other-host"] + argv[6:],
                            argv[:5] + ["openclaw-sandbox", "-o", "ProxyCommand=evil", argv[-1]]):
                with self.assertRaises(adapter.Blocked):
                    adapter.parse_argv(altered)
            config.chmod(0o644)
            with self.assertRaises(adapter.Blocked):
                adapter.parse_argv(argv)


class BoundHelperTests(unittest.TestCase):
    def test_concurrent_first_use_has_one_cell_identity(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            parent = Path(temp) / "cells"
            created = []
            def fake_create(path, cell, seed, service, port):
                created.append(cell)
                (path / cell).mkdir(mode=0o700)
                return {"resource_enforcement": {"strategy": "test-only"}}
            with mock.patch.object(remote, "create", side_effect=fake_create), mock.patch.object(remote, "state_of", return_value={}):
                with concurrent.futures.ThreadPoolExecutor(max_workers=8) as pool:
                    outcomes = list(pool.map(lambda _: remote.bound_cell(parent, ROOT, "ensure"), range(8)))
            self.assertEqual(created, [remote.openclaw_cell_id(ROOT)])
            self.assertEqual({outcome["cell"] for outcome in outcomes}, {created[0]})
            marker = parent / "openclaw-bindings" / f"{created[0]}.json"
            self.assertEqual(stat.S_IMODE(marker.stat().st_mode), 0o600)

    def test_opportunistic_stale_binding_sweep_and_cap(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            parent = Path(temp) / 'cells'
            parent.mkdir(mode=0o700)
            old_cell = remote.openclaw_cell_id(ROOT)
            directory = parent / 'openclaw-bindings'
            directory.mkdir(mode=0o700)
            marker = directory / (old_cell + '.json')
            marker.write_bytes(remote.canonical({'schema':'clawgauge.openclaw-binding.v1',
                                                 'runtime_root':ROOT,'cell':old_cell}))
            marker.chmod(0o600)
            base = parent / old_cell
            base.mkdir(mode=0o700)
            os.utime(marker,(1,1))
            retired=[]
            def fake_destroy(path, cell):
                retired.append(cell)
                base.rmdir()
                return {'cell':cell,'cleanup':'complete'}
            with mock.patch.object(remote, 'destroy', side_effect=fake_destroy):
                result=remote.bound_cell(parent, OTHER, 'status')
            self.assertEqual(result['status'],'absent')
            self.assertEqual(retired,[old_cell])
            self.assertFalse(base.exists())
            self.assertTrue(marker.exists(), 'tombstone must retain exact-root retirement')
            with mock.patch.object(remote,'OPENCLAW_MAX_BINDINGS',0), \
                 self.assertRaises(remote.Blocked):
                remote.sweep_bound_cells(parent)

    def test_retired_cell_cannot_be_recreated_and_absent_cleanup_idempotent(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            parent = Path(temp) / "cells"
            parent.mkdir(mode=0o700)
            self.assertEqual(remote.bound_cell(parent, ROOT, "destroy")["cleanup"], "already-absent")
            marker_dir = parent / "openclaw-bindings"
            marker = marker_dir / (remote.openclaw_cell_id(ROOT) + ".json")
            marker.write_bytes(remote.canonical({"schema": "clawgauge.openclaw-binding.v1",
                                              "runtime_root": ROOT, "cell": remote.openclaw_cell_id(ROOT)}))
            marker.chmod(0o600)
            self.assertEqual(remote.bound_cell(parent, ROOT, "destroy")["cleanup"], "failed-create-absent")
            receipts = parent / "receipts"
            receipts.mkdir(mode=0o700)
            (receipts / (remote.openclaw_cell_id(ROOT) + ".json")).write_text("{}")
            with self.assertRaises(remote.Blocked):
                remote.bound_cell(parent, ROOT, "ensure")


if __name__ == "__main__":
    unittest.main()
