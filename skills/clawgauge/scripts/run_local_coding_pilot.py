#!/usr/bin/env python3
"""Serial, guarded local-model transport for the contained practical coding pilot.
Not Directional-9, agent tool-use qualification, or tamper-proof model ranking.
"""
from __future__ import annotations
import argparse
import json
import os
from pathlib import Path
import signal
import subprocess
import sys
import time
import urllib.request
import urllib.error

import run_practical_coding_pilot as base
from isolated_practical_grader import grade

ROOT = Path(__file__).resolve().parents[1]
TASKS = ['cd-lr-py-exception-cycle', 'cd-fa-py-idempotency', 'cd-xr-py-tenant-bulk-auth']
ROUTES = [('abl_rana27', 'local-abl-rana27', 'Qwen3.8-27B-RANA-abliterated-MLX/6-bit', 18464),
          ('abl_qwen122', 'local-abl-qwen122', 'Qwen3.5-122B-A10B-Abliterated-MLX-3', 18465),
          ('abl_nemotron120', 'local-abl-nemotron120', 'nemotron120-heretic', 18467)]
MAX_BYTES = 1000000
TOKEN_CAP = 16384
CELL_SECONDS = 1800


class OutputTruncated(ValueError):
    """Valid attributable response exhausted its frozen output budget."""


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        raise ValueError('redirects forbidden')


def request(url, payload=None):
    if not any(url.startswith(f'http://127.0.0.1:{r[3]}/v1/') for r in ROUTES):
        raise ValueError('only frozen loopback endpoints allowed')
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), NoRedirect())
    req = urllib.request.Request(url, data=None if payload is None else json.dumps(payload).encode(),
                                 headers={'Content-Type': 'application/json'})
    with opener.open(req, timeout=CELL_SECONDS if payload is not None else 5) as response:
        body = response.read(MAX_BYTES + 1)
        if len(body) > MAX_BYTES:
            raise ValueError('response byte cap exceeded')
        return json.loads(body)


def prepared():
    manifest = json.loads((ROOT/'templates/practical-coding-sol6-oauth.json').read_text())
    manifest['source_root'] = 'resources/clawosseum-runtime'
    manifest['tasks'] = TASKS
    return base.prepare_tasks(manifest, ROOT)[0]


def check_response(body, model):
    if body.get('model') != model:
        raise ValueError('response model mismatch')
    choices = body.get('choices', [])
    if len(choices) != 1:
        raise ValueError('missing/ambiguous response')
    choice = choices[0]
    if choice.get('finish_reason') not in ('stop', 'length') or choice['message'].get('tool_calls'):
        raise ValueError('incomplete response or unexpected tool call')
    usage = body['usage']
    for field in ('prompt_tokens', 'completion_tokens', 'total_tokens'):
        if type(usage.get(field)) is not int or usage[field] < 0:
            raise ValueError('missing usage evidence')
    if usage['completion_tokens'] > TOKEN_CAP or usage['total_tokens'] != usage['prompt_tokens'] + usage['completion_tokens']:
        raise ValueError('usage inconsistency/cap violation')
    if choice.get('finish_reason') == 'length':
        raise OutputTruncated('output token budget exhausted')
    if not isinstance(choice['message'].get('content'), str):
        raise ValueError('missing text content')
    return choice['message']['content']


def infer(port, model, prompt, cell, cap=TOKEN_CAP):
    body = {'model': model, 'messages': [{'role': 'user', 'content': prompt}],
            'temperature': 0, 'max_tokens': cap, 'stream': False}
    request_file = cell/'request.json'
    base.write_json(request_file, {'url': f'http://127.0.0.1:{port}/v1/chat/completions', 'payload': body})
    start = time.monotonic()
    with (cell/'response.json').open('w') as out, (cell/'transport.stderr').open('w') as err:
        try:
            completed = subprocess.run([sys.executable, '-B', __file__, '--request', str(request_file)],
                                       stdout=out, stderr=err, timeout=CELL_SECONDS, check=False)
        except subprocess.TimeoutExpired:
            raise ValueError('request deadline; no retries; stop owned server')
    if completed.returncode:
        raise ValueError('transport failure; inspect transport.stderr; no retry')
    response = json.loads((cell/'response.json').read_text())
    text = check_response(response, model)
    if response['usage']['completion_tokens'] > cap:
        raise ValueError('request-specific token cap violated')
    return text, response['usage'], time.monotonic()-start


def stop(server):
    if server.poll() is None:
        os.killpg(server.pid, signal.SIGTERM)
        try:
            server.wait(timeout=25)
        except subprocess.TimeoutExpired:
            os.killpg(server.pid, signal.SIGKILL)
            server.wait(timeout=10)


def calibrate(run):
    rows = []
    previous = ROOT/'runs/20261001T0019-practical-coding-sol6-oauth/cells'
    for index, item in enumerate(prepared(), 1):
        for label in ('seed', 'saved-reference'):
            cell = run/f'{item.task["id"]}-{label}'
            cell.mkdir()
            source = item.case_root if label == 'seed' else next(previous.glob(f'{index:02d}-*'))/'export'
            result = grade(item, source, cell, 15)
            rows.append({'task': item.task['id'], 'fixture': label, 'grade': result})
            base.write_json(run/'calibration.json', rows)
    ok = all(row['grade']['status'] == ('fail' if row['fixture']=='seed' else 'pass') for row in rows)
    base.write_json(run/'outcome.json', {'status': 'passed' if ok else 'blocked', 'rows': rows})
    return 0 if ok else 2


def campaign(run, fleet):
    tasks = prepared()
    calibration = run/'calibration'
    calibration.mkdir()
    if calibrate(calibration):
        raise ValueError('seed/reference calibration failed; zero model calls')
    fleet = fleet.resolve()
    manifest = {'schema': 'clawgauge.local-practical.v1', 'tasks': TASKS, 'routes': ROUTES,
                'repetitions': 1, 'automatic_retries': 0, 'max_output_tokens': TOKEN_CAP,
                'cell_timeout_seconds': CELL_SECONDS, 'rank_admissible': False,
                'claim_boundary': 'Direct local-service one-shot coding diagnostic; not OpenClaw agent evaluation or tamper-proof ranking.',
                'cache_policy': 'fresh owned server per model; route-native cache; no comparative speed claim',
                'task_manifest_sha256': base.sha256_file(ROOT/'resources/clawosseum-runtime/tasks/coding-depth-practical-v1.json'),
                'controller_sha256': base.sha256_file(Path(__file__)),
                'grader_controller_sha256': base.sha256_file(Path(__file__).with_name('isolated_practical_grader.py')),
                'fleet_sha256': base.sha256_file(fleet/'fleet/models.json'),
                'policy_sha256': base.sha256_file(fleet/'config/residency-policy.json'),
                'prompts': {t.task['id']: t.prompt_sha256 for t in tasks}}
    base.write_json(run/'manifest.json', manifest)
    results = []
    policy = json.loads((fleet/'config/residency-policy.json').read_text())
    for key, route, model, port in ROUTES:
        root = run/route
        root.mkdir()
        if route not in policy['routes'] or route not in policy.get('memory_guards', {}):
            raise ValueError('route missing residency or memory guard')
        # Never connect to or terminate an existing listener.
        import socket
        with socket.socket() as probe:
            if probe.connect_ex(('127.0.0.1', port)) == 0:
                raise ValueError('isolated port already occupied')
        cmd = [str(fleet/'bin/with-local-model-lock'), route, '/usr/bin/python3',
               str(fleet/'scripts/abl_server.py'), key, '--port', str(port)]
        server = None
        try:
            with (root/'server.log').open('w') as log:
                server = subprocess.Popen(cmd, stdout=log, stderr=log, start_new_session=True)
                started = time.monotonic()
                ready = False
                while time.monotonic()-started < 240 and server.poll() is None:
                    try:
                        models = request(f'http://127.0.0.1:{port}/v1/models')
                        ready = model in [r['id'] for r in models['data']]
                        if ready:
                            break
                    except (OSError, ValueError, KeyError):
                        pass
                    time.sleep(2)
                if not ready:
                    raise ValueError('server readiness/memory admission failed')
                canary = root/'canary'; canary.mkdir()
                text, usage, elapsed = infer(port, model, 'Reply exactly LOCAL_BENCH_OK', canary, 64)
                base.write_json(canary/'result.json', {'text': text, 'usage': usage, 'elapsed_seconds': elapsed})
                if text.strip() != 'LOCAL_BENCH_OK':
                    raise ValueError('exact-route output canary failed')
                for item in tasks:
                    cell = root/item.task['id']; cell.mkdir()
                    (cell/'prompt.txt').write_text(item.prompt)
                    try:
                        text, usage, elapsed = infer(port, model, item.prompt, cell)
                    except OutputTruncated as exc:
                        response = json.loads((cell/'response.json').read_text())
                        result = {'route': route, 'task': item.task['id'],
                                  'usage': response['usage'], 'rank_admissible': False,
                                  'response_sha256': base.sha256_file(cell/'response.json'),
                                  'grade': {'status': 'fail', 'score': 0,
                                            'reason': 'output_truncated: '+str(exc)}}
                        results.append(result)
                        base.write_json(cell/'result.json', result)
                        base.write_json(run/'results.json', results)
                        print(json.dumps(result), flush=True)
                        continue
                    result = {'route': route, 'task': item.task['id'], 'usage': usage, 'elapsed_seconds': elapsed,
                              'response_sha256': base.sha256_file(cell/'response.json'), 'rank_admissible': False}
                    try:
                        files, summary = base.parse_candidate(text)
                        base.validate_export_contract(item.task, files)
                        base.write_candidate_workspace(item, cell/'export', files)
                        result['grade'] = grade(item, cell/'export', cell, 15)
                    except base.PilotError as exc:
                        result['grade'] = {'status': 'fail', 'score': 0, 'reason': 'output_contract: '+str(exc)}
                    results.append(result)
                    base.write_json(cell/'result.json', result)
                    base.write_json(run/'results.json', results)
                    print(json.dumps(result), flush=True)
                    if result['grade']['status'] == 'nq':
                        raise ValueError('grader infrastructure failure')
        finally:
            if server is not None:
                stop(server)
    base.write_json(run/'outcome.json', {'status': 'complete', 'results': results, 'rank_admissible': False})
    return 0


def main():
    p = argparse.ArgumentParser()
    p.add_argument('--request', type=Path)
    p.add_argument('--run-dir', type=Path)
    p.add_argument('--fleet', type=Path)
    p.add_argument('--calibrate', action='store_true')
    p.add_argument('--execute', action='store_true')
    a = p.parse_args()
    if a.request:
        r = json.loads(a.request.read_text()); print(json.dumps(request(r['url'], r['payload']))); return 0
    if not a.run_dir or not (a.calibrate or (a.execute and a.fleet)):
        p.error('use --calibrate or --execute --fleet PATH, with a fresh --run-dir')
    a.run_dir.mkdir(parents=True, exist_ok=False)
    try:
        return calibrate(a.run_dir) if a.calibrate else campaign(a.run_dir, a.fleet)
    except Exception as exc:
        base.write_json(a.run_dir/'outcome.json', {'status': 'blocked', 'reason': str(exc), 'rank_admissible': False})
        raise

if __name__ == '__main__':
    raise SystemExit(main())
