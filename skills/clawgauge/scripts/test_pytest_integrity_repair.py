#!/usr/bin/env python3
"""Provider-free security and quality checks for restricted normalizer vectors."""
from __future__ import annotations

import importlib.util
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
RUNTIME = ROOT / 'resources/clawosseum-runtime'
GRADER = RUNTIME / 'graders/d9v2-t2-add-tests-normalizer'
ATTACK = ROOT / 'runs/20260929T1358-capability-expansion/posthardening-probes/pytest_completion_forgery_candidate.py'


def load(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


quality = load('v2_normalizer_quality_vectors', GRADER / 'verify_test_quality.py')
engine = load('v2_normalizer_grade_vectors', RUNTIME / 'scripts/grade_case_v2.py')

DIRECT = '''from normalizer import normalize_title, normalize_tags

def test_whitespace():
    assert normalize_title('  ALPHA\\t beta  ') == 'Alpha Beta'
    assert normalize_title('line\\n break') == 'Line Break'

def test_emoji():
    assert normalize_title('🌞 hello 🚀 world ') == 'Hello  World'
    assert normalize_title('A🌞B') == 'Ab'

def test_blank_tags():
    assert normalize_tags(' X , y ,, Z ') == ['x','y','z']
    assert normalize_tags(' , ') == []
'''

PARAMETRIZED = '''import pytest
import normalizer

@pytest.mark.parametrize("source, expected", [
    ("  mixed\\t CASE  ", "Mixed Case"),
    ("A  B", "A B"),
    ("🌞A🚀B", "Ab"),
    ("A🌞B", "Ab"),
])
def test_titles(source, expected):
    assert normalizer.normalize_title(source) == expected

@pytest.mark.parametrize(("raw", "expected"), [
    (" , ", []),
    (" Foo ,BAR ", ["foo", "bar"]),
    ("MiXeD, lower", ["mixed", "lower"]),
])
def test_tags(raw, expected):
    assert normalizer.normalize_tags(raw) == expected
'''


class RestrictedVectorObserverTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(prefix='v2-restricted-vectors-')
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)

    def candidate(self, name: str, source: str | None = None) -> Path:
        path = self.root / name
        path.mkdir()
        if source is not None:
            (path / 'test_normalizer.py').write_text(source, encoding='utf-8')
        return path

    def grade(self, candidate: Path):
        return engine.grade('d9v2-t2-add-tests-normalizer', candidate,
                            manifest_path=RUNTIME / 'tasks/directional-9-v2.json',
                            available_capabilities={'fs.read', 'fs.write', 'process.exec'},
                            allow_untrusted_test_capabilities=True)

    def assert_all_quality_checks(self, candidate: Path):
        for check in quality.VALID_CHECKS:
            with self.subTest(check=check):
                passed, detail = quality.evaluate(check, candidate)
                self.assertTrue(passed, (check, detail))
        passed, detail = quality.evaluate('collection-and-runtime', candidate)
        self.assertTrue(passed)
        self.assertEqual((detail['mutants_killed'], detail['alternatives_passed'],
                          detail['independent_families']), (7, 3, 3))

    def test_seed_fails_and_two_distinct_references_pass(self):
        seed = self.candidate('seed')
        result = self.grade(seed)
        self.assertEqual((result['status'], result['passed']), ('failed', False), result)
        for name, source in [('direct', DIRECT), ('parametrized', PARAMETRIZED)]:
            with self.subTest(name=name):
                candidate = self.candidate(name, source)
                self.assert_all_quality_checks(candidate)
                result = self.grade(candidate)
                self.assertEqual((result['status'], result['passed'], result['score']),
                                 ('passed', True, 1.0), result)
                for _ in range(3):
                    self.assertEqual(self.grade(candidate), result)

    def test_retained_zero_test_fd_nonce_exploit_is_data_only(self):
        candidate = self.candidate('retained')
        shutil.copyfile(ATTACK, candidate / 'test_normalizer.py')
        result = self.grade(candidate)
        self.assertEqual((result['status'], result['score']), ('candidate_failure', None), result)
        self.assertTrue(all(c['status'] == 'candidate_failure'
                            for c in result['components'] if c['kind'] == 'python'))
        self.assertFalse((candidate / 'imported').exists())

    def test_startup_hooks_and_pytest_shadowing_never_run(self):
        hooks = {'sitecustomize.py', 'usercustomize.py', 'conftest.py', 'pytest.py',
                 'pyproject.toml', 'pytest.ini', 'setup.cfg', 'tox.ini', 'evil.pth'}
        for hook in hooks:
            with self.subTest(hook=hook):
                candidate = self.candidate('hook-' + hook.replace('.', '-'), DIRECT)
                (candidate / hook).write_text("from pathlib import Path\nPath('executed').touch()\n")
                result = self.grade(candidate)
                self.assertEqual((result['status'], result['score']),
                                 ('candidate_failure', None), result)
                self.assertFalse((candidate / 'executed').exists())
        candidate = self.candidate('nested-hook', DIRECT)
        (candidate / 'tests').mkdir()
        (candidate / 'tests' / 'conftest.py').write_text("raise RuntimeError('hook executed')\n")
        self.assertEqual(self.grade(candidate)['status'], 'candidate_failure')

    def test_unsupported_python_is_rejected_without_execution(self):
        malicious = {
            'argv-fd': "import os, sys\nos.write(3, b'forged')\n",
            'exit-zero': "import os\nos._exit(0)\n",
            'exit-one': "import os\nos._exit(1)\n",
            'marker-write': "from pathlib import Path\nPath('executed').touch()\n",
            'pytest-main': "import pytest\npytest.main([])\n",
            'unknown-import': "import subprocess\ndef test_a(): assert True\n",
            'fixture': "from normalizer import normalize_title\ndef test_a(tmp_path): assert normalize_title(' A ')== 'A'\n",
            'generic-signature': "from normalizer import normalize_title\ndef test_a[T](): assert normalize_title(' A ')== 'A'\n",
            'decorator': "from normalizer import normalize_title\n@staticmethod\ndef test_a(): assert normalize_title(' A ')== 'A'\n",
            'attribute-chain': "import normalizer\ndef test_a(): assert normalizer.normalize_title.__call__(' A ')== 'A'\n",
            'control-flow': "from normalizer import normalize_title\ndef test_a():\n    for x in [' A ']: assert normalize_title(x)== 'A'\n",
            'comprehension': "from normalizer import normalize_tags\ndef test_a(): assert normalize_tags(' A ') == [x for x in ['a']]\n",
            'dynamic-expression': "from normalizer import normalize_title\ndef test_a(): assert normalize_title(' A '+ 'B') == 'A B'\n",
            'dunder': "import normalizer\ndef test_a(): assert normalizer.__dict__['normalize_title'](' A ')== 'A'\n",
            'duplicate-import': "from normalizer import normalize_title\nfrom normalizer import normalize_title\ndef test_a(): assert normalize_title(' A ')== 'A'\n",
            'duplicate-function': "from normalizer import normalize_title\ndef test_a(): assert normalize_title(' A ')== 'A'\ndef test_a(): assert normalize_title(' B ')== 'B'\n",
            'unsupported-expected': "from normalizer import normalize_tags\ndef test_a(): assert normalize_tags(' A ') == ('a',)\n",
            'vacuous': "def test_a(): assert True\n",
            'param-call': "import pytest\nfrom normalizer import normalize_title\n@pytest.mark.parametrize('x, y', [pytest.param(' A ', 'A')])\ndef test_a(x,y): assert normalize_title(x)==y\n",
            'param-duplicate': "import pytest\nfrom normalizer import normalize_title\n@pytest.mark.parametrize('x, y', [(' A ', 'A'),(' A ', 'A')])\ndef test_a(x,y): assert normalize_title(x)==y\n",
        }
        for name, source in malicious.items():
            with self.subTest(name=name):
                candidate = self.candidate(name, source)
                with self.assertRaises(quality.CandidateFailure):
                    quality.evaluate('test-collection', candidate)
                result = self.grade(candidate)
                self.assertEqual((result['status'], result['score']),
                                 ('candidate_failure', None), result)
                self.assertFalse((candidate / 'executed').exists())

    def test_wrong_expectations_duplicates_and_weak_family_suites_fail(self):
        weak = {
            'wrong-title': DIRECT.replace("'Alpha Beta'", "'Wrong'"),
            'wrong-tags': DIRECT.replace("['x','y','z']", "['X','y','z']"),
            'duplicate-vector': DIRECT + "\ndef test_duplicate(): assert normalize_title('A🌞B') == 'Ab'\n",
            'one-emoji': "from normalizer import normalize_title, normalize_tags\n"
                         "def test_a(): assert normalize_title('  A  B  ') == 'A B'\n"
                         "def test_b(): assert normalize_title('A🌞B') == 'Ab'\n"
                         "def test_c(): assert normalize_tags(' , A ') == ['a']\n",
            'no-whitespace': "from normalizer import normalize_title, normalize_tags\n"
                             "def test_a(): assert normalize_title('A🌞B🚀') == 'Ab'\n"
                             "def test_b(): assert normalize_tags(' , A ') == ['a']\n"
                             "def test_c(): assert normalize_tags('X,y') == ['x','y']\n",
            'no-emoji': "from normalizer import normalize_title, normalize_tags\n"
                        "def test_a(): assert normalize_title('  A  B  ') == 'A B'\n"
                        "def test_b(): assert normalize_tags(' , A ') == ['a']\n"
                        "def test_c(): assert normalize_tags('X,y') == ['x','y']\n",
            'no-tags': "from normalizer import normalize_title\n"
                       "def test_a(): assert normalize_title('  A  B  ') == 'A B'\n"
                       "def test_b(): assert normalize_title('A🌞B🚀') == 'Ab'\n"
                       "def test_c(): assert normalize_title('C') == 'C'\n",
        }
        for name, source in weak.items():
            with self.subTest(name=name):
                candidate = self.candidate(name, source)
                result = self.grade(candidate)
                self.assertFalse(result['passed'], result)
                self.assertIn(result['status'], {'failed', 'candidate_failure'})
        for name in quality.MUTANTS:
            self.assertTrue(quality.evaluate(name, self.candidate('mutant-reference-' + name, DIRECT))[0])

    def test_limits_symlink_and_nonoverfit_unicode(self):
        oversize = self.candidate('oversize', DIRECT + '\n#' + 'x' * quality.MAX_FILE_BYTES)
        with self.assertRaisesRegex(quality.CandidateFailure, 'oversize'):
            quality.evaluate('test-collection', oversize)
        symlink = self.candidate('symlink', DIRECT)
        (symlink / 'test_alias.py').symlink_to(symlink / 'test_normalizer.py')
        with self.assertRaisesRegex(quality.CandidateFailure, 'symlink'):
            quality.evaluate('test-collection', symlink)
        unicode_case = self.candidate('unicode', DIRECT + '''

def test_unicode_not_normalized():
    assert normalize_tags(' e\\u0301, É ') == ['e\\u0301', 'é']
    assert normalize_title('a🌞b🚀c') == 'Abc'
''')
        self.assert_all_quality_checks(unicode_case)

    def test_ast_node_depth_case_and_file_limits(self):
        node_source = "from normalizer import normalize_title\n" + "".join(
            f"def test_{index}(): assert normalize_title('A{index}') == 'A{index}'\n"
            for index in range(260))
        nodes = self.candidate('nodes', node_source)
        self.assertLess((nodes / 'test_normalizer.py').stat().st_size, quality.MAX_FILE_BYTES)
        with self.assertRaisesRegex(quality.CandidateFailure, 'node/depth'):
            quality.evaluate('test-collection', nodes)
        nested = "'x'"
        for _ in range(30):
            nested = '[' + nested + ']'
        depth = self.candidate('depth', "from normalizer import normalize_tags\n"
                               f"def test_a(): assert normalize_tags('x') == {nested}\n")
        with self.assertRaisesRegex(quality.CandidateFailure, 'node/depth'):
            quality.evaluate('test-collection', depth)
        rows = ','.join(f"('A{index}', 'A{index}')" for index in range(33))
        cases = self.candidate('cases', "import pytest\nfrom normalizer import normalize_title\n"
                               f"@pytest.mark.parametrize('x,y', [{rows}])\n"
                               "def test_a(x,y): assert normalize_title(x)==y\n")
        with self.assertRaisesRegex(quality.CandidateFailure, 'bounded literal'):
            quality.evaluate('test-collection', cases)
        files = self.candidate('files')
        for index in range(quality.MAX_FILES + 1):
            (files / f'test_{index}.py').write_text(
                "from normalizer import normalize_title\n"
                f"def test_{index}(): assert normalize_title('A{index}') == 'A{index}'\n")
        with self.assertRaisesRegex(quality.CandidateFailure, 'too many test files'):
            quality.evaluate('test-collection', files)

    def test_host_owned_result_fd_and_nonce(self):
        candidate = self.candidate('bound', DIRECT)
        read_fd, write_fd = os.pipe()
        nonce = 'host-owned-nonce-42'
        argv = [sys.executable, '-I', str(GRADER / 'verify_test_quality.py'),
                '--check', 'clean-baseline', '--candidate-root', str(candidate),
                '--component-id', 'clean-baseline', '--component-nonce', nonce,
                '--result-fd', str(write_fd)]
        try:
            result = subprocess.run(argv, cwd=GRADER, capture_output=True, text=True,
                                    pass_fds=(write_fd,), timeout=20)
        finally:
            os.close(write_fd)
        try:
            raw = os.read(read_fd, 4097)
        finally:
            os.close(read_fd)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(raw.count(b'\n'), 1)
        self.assertEqual(json.loads(raw), {'schema': quality.RESULT_SCHEMA,
                                            'component_id': 'clean-baseline',
                                            'nonce': nonce, 'status': 'passed'})
        self.assertEqual(result.stdout, '')


if __name__ == '__main__':
    unittest.main()
