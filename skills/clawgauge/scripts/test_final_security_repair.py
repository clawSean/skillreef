#!/usr/bin/env python3
"""Provider-free regressions for the audited C1/C2/H1/H2/M1/L1 repairs."""
from __future__ import annotations

import importlib.util
import concurrent.futures
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
ENGINE = ROOT / 'resources/clawosseum-runtime/scripts/grade_case_v2.py'
MANIFEST = ROOT / 'resources/clawosseum-runtime/tasks/directional-9-v2.json'
AUDIT = ROOT / 'runs/20260929T1358-capability-expansion/reviews/final-independent-security-audit.json'
sys.path.insert(0, str(ROOT / 'scripts'))
import clawgauge_ssh_autobind as adapter
import v2_controller as controller
spec = importlib.util.spec_from_file_location('final_repair_engine', ENGINE)
engine = importlib.util.module_from_spec(spec)
assert spec and spec.loader
spec.loader.exec_module(engine)


class FailClosedDynamicTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix='cg-final-repair-')
        self.addCleanup(self.temp.cleanup)
        self.candidate = Path(self.temp.name) / 'candidate'
        self.candidate.mkdir()
        self.task = next(t for t in json.loads(MANIFEST.read_text())['tasks']
                         if t['id'] == 'd9v2-t1-bugfix-discount')

    def grade(self, *, synthetic=False):
        return engine.grade(self.task['id'], self.candidate, manifest_path=MANIFEST,
                            available_capabilities=set(self.task['required_capabilities']) if synthetic else None,
                            allow_untrusted_test_capabilities=synthetic)

    def test_all_nine_direct_production_tasks_are_nq_before_component_launch(self):
        manifest = json.loads(MANIFEST.read_text())
        for task in manifest['tasks']:
            with self.subTest(task=task['id']):
                result = engine.grade(task['id'], self.candidate, manifest_path=MANIFEST)
                self.assertEqual(result['status'], 'not_qualified')
                self.assertFalse(result['rank_admissible'])
                self.assertEqual(result['components'], [])
                self.assertIn('trusted_controller_pid_namespace_receipt_not_integrated', result['blockers'])

    def test_audited_zero_api_inner_rpc_forgery_is_never_launched(self):
        prior = json.loads(AUDIT.read_text())['proofs']['direct_rpc_forgery']
        self.assertEqual((prior['actual']['status'], prior['actual']['score']), ('passed', 1.0))
        source = prior['candidate_source']
        (self.candidate / 'pricing.py').write_text(source)
        self.assertFalse((self.candidate / 'cart.py').exists())
        for synthetic in (False, True):
            grade = self.grade(synthetic=synthetic)
            self.assertEqual(grade['status'], 'not_qualified')
            self.assertEqual(grade['components'], [])
            self.assertFalse(grade['passed'])
        self.assertEqual(engine.UNQUALIFIED_DYNAMIC_TASKS,
                         frozenset({'d9v2-t1-bugfix-discount', 'd9v2-t2-config-loader',
                                    'd9v2-t4-cross-repo-migration', 'd9v2-t4-delegation-repair',
                                    'd9v2-t4-browser-research-and-code'}))

    def test_hidden_grader_read_and_import_time_payloads_cannot_run(self):
        marker = self.candidate / 'imported'
        self.assertTrue(json.loads(AUDIT.read_text())['proofs']['remote_grader_visibility_corrected']['candidate_read_hidden_grader'])
        common = ROOT / 'resources/clawosseum-runtime/graders/d9v2-common/verify.py'
        payloads = [
            f"from pathlib import Path\nPath({str(marker)!r}).touch()\nraise ValueError(Path({str(common)!r}).read_text()[:30])\n",
            'import os; os._exit(0)\n', 'import sys; sys.exit(0)\n',
            "print('passed')\n", "raise ValueError('passed')\n",
            'import signal; signal.signal(signal.SIGTERM, signal.SIG_IGN)\n',
            'import os; os.fork()\n',
            "import subprocess; subprocess.Popen(['true'])\n",
            "import sys; print(sys.argv)\n",
        ]
        for source in payloads:
            with self.subTest(source=source):
                (self.candidate / 'pricing.py').write_text(source)
                result = self.grade(synthetic=True)
                self.assertEqual(result['status'], 'not_qualified')
                self.assertEqual(result['components'], [])
                self.assertFalse(marker.exists())

    def test_direct_production_setsid_escape_payload_is_not_launched(self):
        marker = self.candidate / 'escaped-child'
        child = f"from pathlib import Path;Path({str(marker)!r}).touch()"
        (self.candidate / 'pricing.py').write_text(
            'import subprocess,sys\n'
            f'subprocess.Popen([sys.executable,"-c",{child!r}],start_new_session=True, '
            'stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)\n')
        result = self.grade(synthetic=False)
        self.assertEqual(result['status'], 'not_qualified')
        self.assertIn('trusted_controller_pid_namespace_receipt_not_integrated', result['blockers'])
        self.assertFalse(marker.exists())

    def test_common_wrapper_has_no_candidate_worker_or_inner_rpc(self):
        source = (ROOT / 'resources/clawosseum-runtime/graders/d9v2-common/verify.py').read_text()
        self.assertNotIn('d9v2-rpc', source)
        self.assertNotIn('candidate-worker', source)
        self.assertNotIn('spec.loader.exec_module', source)


class QuotaAndCleanupTests(unittest.TestCase):
    def test_rlimit_only_cell_is_not_rank_admissible(self):
        row = {'cell_id': 'cell-a', 'status': 'passed', 'verifier': {
            'resource_enforcement': {'source': 'trusted-controller', 'cell_id': 'cell-a',
                                     'aggregate_cell_cpu_quota': False,
                                     'aggregate_cell_memory_quota': False,
                                     'aggregate_cell_process_quota': False,
                                     'aggregate_cpu_seconds': 15,
                                     'aggregate_memory_bytes': 1024**3,
                                     'aggregate_processes': 128}}}
        gate = controller.aggregate_quota_gate([row] * 108)
        self.assertFalse(gate['admissible'])
        for name in ('aggregate_cell_cpu_quota', 'aggregate_cell_memory_quota',
                     'aggregate_cell_process_quota'):
            copy = json.loads(json.dumps(row))
            copy['verifier']['resource_enforcement'][name] = True
            self.assertFalse(controller.aggregate_quota_gate([copy] * 108)['admissible'])

    def test_concurrent_map_creation_cannot_exceed_cap(self):
        root = '/work/crabbox/openclaw-sandboxes/openclaw-ssh-workspace-' + 'a'*32
        dirs = ['/tmp/openclaw-sandbox-exec-33333333-4444-4555-8666-777777777777',
                '/tmp/openclaw-sandbox-exec-44444444-5555-4666-8777-888888888888']
        def create(directory):
            try:
                adapter.store_map(directory, root)
                return 'created'
            except adapter.Blocked:
                return 'blocked'
        with tempfile.TemporaryDirectory() as temp, \
                mock.patch.object(adapter, 'MAP_ROOT', Path(temp)/'maps'), \
                mock.patch.object(adapter, 'MAX_MAPS', 1):
            with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
                results = list(pool.map(create, dirs))
            self.assertEqual(sorted(results), ['blocked', 'created'])
            self.assertEqual(len(list(adapter.MAP_ROOT.glob('*.json'))), 1)

    def test_local_map_expiry_sweep_and_capacity(self):
        first = '/tmp/openclaw-sandbox-exec-11111111-2222-4333-8444-555555555555'
        second = '/tmp/openclaw-sandbox-exec-22222222-3333-4444-8555-666666666666'
        root = '/work/crabbox/openclaw-sandboxes/openclaw-ssh-workspace-' + 'a'*32
        with tempfile.TemporaryDirectory() as temp, \
                mock.patch.object(adapter, 'MAP_ROOT', Path(temp)/'maps'), \
                mock.patch.object(adapter, 'MAX_MAPS', 1):
            adapter.store_map(first, root)
            with self.assertRaises(adapter.Blocked):
                adapter.store_map(second, root)
            old = adapter._map_file(first)
            os.utime(old, (1, 1))
            swept = adapter.sweep_maps()
            self.assertEqual(swept['expired'], 1)
            self.assertFalse(old.exists())
            adapter.store_map(second, root)
            self.assertEqual(adapter.load_map(second), root)
            # Even an over-cap abandoned map set can be reclaimed on use.
            adapter._map_file(first).write_text('{}')
            adapter._map_file(first).chmod(0o600)
            os.utime(adapter._map_file(first), (1, 1))
            adapter._map_file(second).touch()
            self.assertEqual(adapter.sweep_maps()['expired'], 1)
            self.assertFalse(adapter._map_file(first).exists())
            with self.assertRaises(adapter.Blocked):
                adapter.load_map(first)


if __name__ == '__main__':
    unittest.main()
