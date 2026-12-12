"""Disposable VM grading for the practical diagnostic, never public ranking.

No candidate code executes on macOS. The legacy grader shares its Linux process
with candidate imports: verdict forgery remains possible, so score is advisory.
"""
from __future__ import annotations
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import time
import uuid

IMAGE = 'clawlab-openclaw:26.04-arm64'
DIGEST = 'sha256:7911e2c45c6e9696553f3664808a3acaa69c02edc30a96ed821cdf580a3274fb'
LIMIT = 1024 * 1024


def image_verified(binary):
    result = subprocess.run([binary, 'image', 'inspect', IMAGE], capture_output=True,
                            text=True, timeout=15, check=True)
    rows = json.loads(result.stdout)
    if len(rows) != 1 or rows[0]['configuration']['descriptor']['digest'] != DIGEST:
        raise ValueError('grader image digest mismatch; qualify replacement explicitly')


def command(binary, name, export, grader, verifier):
    return [binary, 'run', '--rm', '--name', name, '--entrypoint', 'python3',
            '--network', 'none', '--cpus', '1', '--memory', '512M',
            '--uid', '65534', '--gid', '65534', '--cap-drop', 'ALL',
            '--ulimit', 'nproc=32:32', '--ulimit', 'nofile=128:128',
            '--ulimit', 'fsize=1048576:1048576', '--ulimit', 'core=0:0',
            '--read-only', '--tmpfs', '/tmp',
            '--mount', f'type=bind,source={export},target=/candidate,readonly',
            '--mount', f'type=bind,source={grader},target=/grader,readonly',
            IMAGE, '-I', f'/grader/{verifier}', '--candidate-root', '/candidate']


def copy_regular(source, destination):
    source = source.resolve()
    destination.mkdir(mode=0o755)
    count = size = 0
    for entry in sorted(source.rglob('*')):
        count += 1
        if count > 256 or entry.is_symlink():
            raise ValueError('unsafe or excessive grader input')
        target = destination / entry.relative_to(source)
        if entry.is_dir():
            target.mkdir(mode=0o755)
        elif entry.is_file() and entry.stat().st_nlink == 1:
            size += entry.stat().st_size
            if size > 4 * LIMIT:
                raise ValueError('grader input exceeds byte cap')
            shutil.copyfile(entry, target)
            target.chmod(0o644)
        else:
            raise ValueError('nonregular grader input')


def grade(prepared, export_root, cell_root, grace):
    start = time.monotonic()
    result = {'status': 'nq', 'score': None, 'rank_admissible': False,
              'claim_boundary': 'Contained practical diagnostic; candidate-visible grader verdict is not tamper-proof.'}
    binary = shutil.which('container')
    if not binary:
        return result | {'reason': 'Apple Container unavailable; host execution forbidden'}
    name = 'cg-grade-' + uuid.uuid4().hex[:16]
    try:
        image_verified(binary)
        with tempfile.TemporaryDirectory(prefix='cg-grader-') as temp:
            root = Path(temp)
            root.chmod(0o755)
            copy_regular(export_root, root / 'candidate')
            copy_regular(prepared.grader_root, root / 'grader')
            argv = command(binary, name, root / 'candidate', root / 'grader', prepared.verifier.name)
            # File-backed, actively bounded output: never accumulate candidate output in RAM.
            with (cell_root / 'grader.stdout').open('wb') as out, (cell_root / 'grader.stderr').open('wb') as err:
                process = subprocess.Popen(argv, stdout=out, stderr=err,
                    env={'PATH': os.defpath + ':/usr/local/bin', 'HOME': str(Path.home())},
                    start_new_session=True)
                deadline = time.monotonic() + prepared.grader_timeout_seconds + grace
                reason = None
                while process.poll() is None:
                    if time.monotonic() > deadline:
                        reason = 'grader_timeout'
                    if out.tell() + err.tell() > LIMIT:
                        reason = 'grader_output_limit'
                    if reason:
                        subprocess.run([binary, 'kill', name], capture_output=True, timeout=15)
                        process.kill()
                        process.wait(timeout=10)
                        return result | {'reason': reason}
                    time.sleep(.05)
            stdout = (cell_root / 'grader.stdout').read_bytes()[:4096].decode('utf8', 'replace').strip()
            stderr = (cell_root / 'grader.stderr').read_bytes()[:4096].decode('utf8', 'replace')
            result.update(returncode=process.returncode, stdout=stdout, stderr=stderr)
            if process.returncode in (0, 1) and stdout.startswith(('PASS ', 'FAIL ')):
                passed = process.returncode == 0 and stdout.startswith('PASS ')
                result.update(status='pass' if passed else 'fail', score=float(passed))
            else:
                result['reason'] = 'grader_infrastructure_failure'
    except (OSError, ValueError, KeyError, subprocess.SubprocessError) as exc:
        result['reason'] = 'grader_infrastructure_failure: ' + str(exc)
    finally:
        # Remove only the unique disposable VM owned by this invocation.
        subprocess.run([binary, 'delete', '--force', name], capture_output=True, timeout=20)
    return result | {'elapsed_seconds': time.monotonic() - start, 'image_digest': DIGEST}
