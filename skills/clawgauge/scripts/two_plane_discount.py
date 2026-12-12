#!/usr/bin/env python3
"""Provider-free, non-rank-admissible two-plane discount observation proof.

Candidate Python runs only in the remote artifact phase, which mounts /export
but neither /grader nor the controller key. The external observer validates a
bounded HMAC-bound event and untrusted values, then owns the verdict. This is a
single-task proof, not an integrated production quality/route/quota producer.
"""
from __future__ import annotations

import ast
import hashlib
import hmac
import json
from typing import Any

SCHEMA = 'clawgauge.discount-observation.v1'
VECTORS = [(137,13),(12345,17),(9999,27),(210001,33),(0,0),(0,50),(101,0),(101,33),(1,50)]
MAX_OBSERVATION = 2048
BANNED_NAMES = {'__import__','eval','exec','compile','open','print','input',
                'globals','locals','vars','breakpoint','getattr','setattr',
                'os','sys','signal','subprocess','inspect'}

# Public runner, not a private grader. Its stdout is candidate-controlled data.
RUNNER = '''import json,sys
sys.path.insert(0,"/export")
import pricing,cart
pairs=%r
values=[]
for fn in (pricing.apply_discount,cart.checkout_total):
 for a,b in pairs: values.append(fn(a,b))
print(json.dumps({"schema":"clawgauge.discount-observation.v1","nonce":sys.argv[1],"values":values},separators=(",",":")))
''' % VECTORS


def canonical(value: Any) -> bytes:
    return json.dumps(value, sort_keys=True, separators=(',', ':'), ensure_ascii=False, allow_nan=False).encode()


def public_api_contract(files: dict[str, bytes]) -> bool:
    """Narrow public demo grammar; no top-level executable expression/decorator."""
    if set(files) != {'pricing.py','cart.py'} or any(len(v) > 16_384 for v in files.values()):
        return False
    for name, required in (('pricing.py','apply_discount'), ('cart.py','checkout_total')):
        try:
            tree = ast.parse(files[name].decode('utf-8'), filename=name)
        except (SyntaxError, UnicodeError, ValueError):
            return False
        functions = [node for node in tree.body if isinstance(node, ast.FunctionDef)]
        if len([node for node in functions if node.name == required]) != 1:
            return False
        for node in tree.body:
            if isinstance(node, ast.FunctionDef):
                if node.decorator_list or node.args.defaults or any(v is not None for v in node.args.kw_defaults):
                    return False
                annotations = [arg.annotation for arg in node.args.posonlyargs + node.args.args + node.args.kwonlyargs]
                annotations.append(node.returns)
                if any(annotation is not None and (not isinstance(annotation, ast.Name) or annotation.id not in {'int','str','dict','object'})
                       for annotation in annotations):
                    return False
            elif name == 'cart.py' and isinstance(node, ast.ImportFrom):
                if node.module != 'pricing' or [(a.name,a.asname) for a in node.names] != [('apply_discount',None)]:
                    return False
            else:
                return False
        if any(isinstance(node, ast.Name) and node.id in BANNED_NAMES for node in ast.walk(tree)):
            return False
    return True


def authenticated_artifact(events: list[dict], key: bytes, *, cell: str,
                           export_id: str, result_id: str, result: bytes,
                           export_sha256: str) -> str:
    if len(key) < 32 or not 1 <= len(events) <= 32 or len(result) > MAX_OBSERVATION:
        raise ValueError('unbounded or unauthenticated observation')
    previous = '0'*64
    export_seen = False
    matched = []
    for row in events:
        body = {field: row[field] for field in ('schema','cell','event','utc','previous','details')}
        if row['cell'] != cell or row['previous'] != previous:
            raise ValueError('cross-cell or broken event chain')
        digest = hashlib.sha256(canonical(body)).hexdigest()
        if digest != row['digest'] or not hmac.compare_digest(
                hmac.new(key, digest.encode(), hashlib.sha256).hexdigest(), row['hmac_sha256']):
            raise ValueError('event HMAC mismatch')
        previous = digest
        if row['event'] == 'export' and row['details'].get('export_id') == export_id and \
                row['details'].get('candidate_export_sha256') == export_sha256:
            export_seen = True
        if row['event'] == 'artifact' and row['details'].get('result_id') == result_id:
            matched.append(row)
    if not export_seen or len(matched) != 1:
        raise ValueError('export or artifact event missing/replayed')
    details = matched[0]['details']
    if details.get('cell') != cell or details.get('export_id') != export_id or \
            details.get('candidate_export_sha256') != export_sha256 or \
            details.get('result_sha256') != hashlib.sha256(result).hexdigest() or \
            details.get('grader_sha256') is not None or details.get('artifact_result_sha256') is not None:
        raise ValueError('artifact result/export/cell binding mismatch')
    return matched[0]['digest']


def grade_observation(*, files: dict[str, bytes], result: bytes, events: list[dict],
                      key: bytes, cell: str, export_id: str, result_id: str,
                      export_sha256: str, nonce: str, consumed: set[str]) -> dict:
    observed_export = hashlib.sha256(canonical({name: hashlib.sha256(value).hexdigest()
                                               for name, value in sorted(files.items())})).hexdigest()
    if observed_export != export_sha256:
        raise ValueError('candidate bytes/export hash mismatch')
    if not public_api_contract(files):
        return {'status':'not_qualified','passed':False,'score':None,
                'reason':'public API/static import grammar missing or unsafe',
                'evidence_tier':'provider-free-two-plane-only'}
    digest = authenticated_artifact(events, key, cell=cell, export_id=export_id,
                                    result_id=result_id, result=result,
                                    export_sha256=export_sha256)
    if digest in consumed:
        raise ValueError('observation replay')
    consumed.add(digest)
    try:
        if not result.endswith(b'\n') or result.count(b'\n') != 1:
            raise ValueError('observation frame malformed')
        row = json.loads(result)
        if set(row) != {'schema','nonce','values'} or row['schema'] != SCHEMA or row['nonce'] != nonce or \
                type(row['values']) is not list or len(row['values']) != 2*len(VECTORS) or \
                any(type(value) is not int for value in row['values']):
            raise ValueError('observation fields mismatch')
        expected = [a*(100-b)//100 for _ in range(2) for a,b in VECTORS]
        passed = row['values'] == expected
    except (UnicodeError, ValueError, TypeError, KeyError):
        passed = False
    return {'status':'passed' if passed else 'failed','passed':passed,
            'score':1.0 if passed else 0.0,
            'evidence_tier':'provider-free-two-plane-only',
            'observation_event_digest':digest}
