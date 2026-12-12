#!/usr/bin/env python3
"""Opt-in disposable Apple Container proof of one provider-free two-plane task."""
from __future__ import annotations

import base64
import hashlib
import json
import os
import secrets
import shlex
import subprocess
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from two_plane_discount import RUNNER, grade_observation, public_api_contract

HERE = Path(__file__).resolve().parent
HELPER = HERE / 'clawgauge_containment_remote.py'
PROOF_OUT = HERE.parent / 'runs/20260929T1358-capability-expansion/reviews/two-plane-discount-proof.json'
SSH = ['/usr/bin/ssh','-F','/dev/null','-T','-p','22','-i',
       '~/Library/Application Support/crabbox/testboxes/cbx_981609ec9069/id_ed25519',
       '-o','IdentitiesOnly=yes',
       '-o','UserKnownHostsFile=~/projects/clawosseum/artifacts/containment/clawosseum-ssh.known_hosts',
       '-o','StrictHostKeyChecking=yes','-o','UpdateHostKeys=no','crabbox@192.168.64.2']


def ssh(argv: list[str] | str, data: bytes | None = None, timeout: int = 90):
    command = shlex.join(argv) if isinstance(argv, list) else argv
    return subprocess.run([*SSH,command],input=data,capture_output=True,timeout=timeout)


def invoke(argv: list[str], timeout: int = 90) -> dict:
    result = ssh(argv, timeout=timeout)
    if result.returncode:
        raise AssertionError(f'remote rc={result.returncode}: {result.stderr[-800:]!r}')
    return json.loads(result.stdout)


def encoded(value: str) -> str:
    return base64.b64encode(value.encode()).decode()


@unittest.skipUnless(os.getenv('CLAWGAUGE_RUN_TWO_PLANE_PROOF') == '1',
                     'opt-in disposable two-plane Apple Container proof')
class TwoPlaneDiscountRemote(unittest.TestCase):
    def test_reference_attack_tamper_replay_cross_cell_and_cleanup(self):
        staged = ssh('d=$(mktemp -d /work/crabbox/cg-two-plane-XXXXXXXX); '
                     'chmod 700 "$d"; cat > "$d/helper.py"; chmod 700 "$d/helper.py"; printf "%s" "$d"',
                     HELPER.read_bytes(), 30)
        self.assertEqual(staged.returncode,0,staged.stderr.decode())
        root = Path(staged.stdout.decode())
        self.assertEqual(root.parent,Path('/work/crabbox'))
        self.assertTrue(root.name.startswith('cg-two-plane-'))
        helper,parent = str(root/'helper.py'),str(root/'cells')
        cells: list[str] = []
        destroyed: set[str] = set()
        proof = {'schema':'clawgauge.two-plane-discount-proof.v1',
                 'helper_sha256':hashlib.sha256(HELPER.read_bytes()).hexdigest(),
                 'observer_sha256':hashlib.sha256((HERE/'two_plane_discount.py').read_bytes()).hexdigest(),
                 'disposable_root':str(root),'rank_admissible':False,'model_calls':0}
        pricing = b'def apply_discount(subtotal_cents: int, discount_percent: int) -> int:\n    return subtotal_cents * (100 - discount_percent) // 100\n'
        cart = (HERE.parent/'resources/clawosseum-runtime/agent-workspace/cases/t1-bugfix-discount/cart.py').read_bytes()
        reference_files = {'pricing.py':pricing,'cart.py':cart}
        self.assertTrue(public_api_contract(reference_files))

        def create(seed_name: str, files: dict[str,bytes]) -> tuple[str,dict]:
            seed = root/seed_name
            made=ssh(['mkdir','-m','700',str(seed)])
            self.assertEqual(made.returncode,0,made.stderr.decode())
            for name,payload in files.items():
                sent=ssh('cat > '+shlex.quote(str(seed/name)),payload)
                self.assertEqual(sent.returncode,0,sent.stderr.decode())
            cell=secrets.token_hex(16)
            made=invoke(['python3',helper,'create','--parent',parent,'--cell',cell,'--seed',str(seed)])
            cells.append(cell)
            self.assertFalse(made['resource_enforcement']['aggregate_cell_cpu_quota'])
            export=invoke(['python3',helper,'export','--parent',parent,'--cell',cell,
                           '--entries-b64',encoded(json.dumps(sorted(files)))])
            return cell,export

        def destroy(cell: str) -> dict:
            result=invoke(['python3',helper,'destroy','--parent',parent,'--cell',cell])
            destroyed.add(cell)
            audit=invoke(['python3',helper,'audit','--parent',parent,'--cell',cell])
            self.assertTrue(audit['valid'])
            self.assertEqual(result['receipt_sha256'],audit['receipt_sha256'])
            return result

        try:
            secret=ssh(['mkdir','-m','700',str(root/'grader')])
            self.assertEqual(secret.returncode,0,secret.stderr.decode())
            secret=ssh('cat > '+shlex.quote(str(root/'grader/secret.txt')),b'grader-canary-private\n')
            self.assertEqual(secret.returncode,0,secret.stderr.decode())
            cell,export=create('reference-seed',reference_files)
            nonce=secrets.token_hex(24)
            runner='test ! -e /grader && test ! -e /workspace && '+shlex.join(['python3','-I','-c',RUNNER,nonce])
            artifact=invoke(['python3',helper,'artifact','--parent',parent,'--cell',cell,
                             '--export-id',export['export_id'],'--command-b64',encoded(runner)])
            result_path=root/'cells'/cell/f"artifact-result-{artifact['result_id']}.bin"
            raw=ssh(['cat',str(result_path)]).stdout
            self.assertEqual(hashlib.sha256(raw).hexdigest(),artifact['result_sha256'])
            events=json.loads('[]')
            fetched=ssh(['cat',str(root/'cells'/cell/'events.jsonl')])
            self.assertEqual(fetched.returncode,0)
            events=[json.loads(line) for line in fetched.stdout.splitlines()]
            key=ssh(['cat',str(root/'cells'/'receipt.key')]).stdout
            self.assertEqual(len(key),32)
            args={'files':reference_files,'result':raw,'events':events,'key':key,
                  'cell':cell,'export_id':export['export_id'],'result_id':artifact['result_id'],
                  'export_sha256':export['candidate_export_sha256'],'nonce':nonce}
            seen=set()
            verdict=grade_observation(**args,consumed=seen)
            self.assertEqual(verdict['status'],'passed')
            self.assertEqual(verdict['evidence_tier'],'provider-free-two-plane-only')
            with self.assertRaisesRegex(ValueError,'replay'):
                grade_observation(**args,consumed=seen)
            with self.assertRaisesRegex(ValueError,'binding'):
                grade_observation(**{**args,'result':raw.replace(b'"values"',b'"tamper"')},consumed=set())
            with self.assertRaisesRegex(ValueError,'cross-cell'):
                grade_observation(**{**args,'cell':secrets.token_hex(16)},consumed=set())
            with self.assertRaisesRegex(ValueError,'export or artifact'):
                grade_observation(**{**args,'export_id':secrets.token_hex(8)},consumed=set())
            forged=json.loads((HERE.parent/'runs/20260929T1358-capability-expansion/reviews/final-independent-security-audit.json').read_text())['proofs']['direct_rpc_forgery']['candidate_source'].encode()
            self.assertFalse(public_api_contract({'pricing.py':forged}))
            proof['reference']={'cell':cell,'export_sha256':export['candidate_export_sha256'],
                                'artifact_event_digest':verdict['observation_event_digest'],
                                'verdict':verdict['status'],'candidate_root':str(root/'cells'/cell),
                                'grader_root':str(HERE)}
            proof['tamper_replay_cross_cell_rejected']=True
            proof['audited_zero_api_static_gate']='not_qualified'
            destroy(cell)

            # Independently re-create the C1 read attempt inside another fresh
            # candidate-only artifact namespace. It cannot see /grader/secret.
            attack=b"from pathlib import Path\nPath('/grader/secret.txt').read_text()\ndef apply_discount(a,b): return a*(100-b)//100\n"
            second,second_export=create('visibility-attack-seed',{'pricing.py':attack,'cart.py':cart})
            self.assertNotEqual(second,cell)
            self.assertFalse(public_api_contract({'pricing.py':attack,'cart.py':cart}))
            bad=ssh(['python3',helper,'artifact','--parent',parent,'--cell',second,
                     '--export-id',second_export['export_id'],
                     '--command-b64',encoded(shlex.join(['python3','-I','-c',RUNNER,secrets.token_hex(24)]))])
            self.assertEqual(bad.returncode,74,bad.stderr[-600:].decode())
            self.assertIn(b'No such file',bad.stderr)
            proof['hidden_grader_attack']={'cell':second,'candidate_read_hidden_grader':False,
                                           'artifact_exit_code':bad.returncode,'verdict':'not_qualified'}
            destroy(second)
            self.assertEqual(invoke(['python3',helper,'destroy','--parent',parent,'--cell',second])['cleanup'],'already-complete')
            # No scheduler: an unrelated helper use opportunistically sweeps an
            # abandoned OpenClaw-bound root while preserving its tombstone.
            runtime='/work/crabbox/openclaw-sandboxes/openclaw-ssh-workspace-'+secrets.token_hex(16)
            sibling='/work/crabbox/openclaw-sandboxes/openclaw-ssh-workspace-'+secrets.token_hex(16)
            bound=invoke(['python3',helper,'openclaw-ensure','--parent',parent,'--runtime-root',runtime])
            bound_cell=bound['cell']
            cells.append(bound_cell)
            marker=root/'cells'/'openclaw-bindings'/f'{bound_cell}.json'
            stale=ssh(['python3','-I','-c','import os,sys;os.utime(sys.argv[1],(1,1))',str(marker)])
            self.assertEqual(stale.returncode,0,stale.stderr.decode())
            sibling_status=invoke(['python3',helper,'openclaw-status','--parent',parent,'--runtime-root',sibling])
            self.assertEqual(sibling_status['status'],'absent')
            old_status=invoke(['python3',helper,'openclaw-status','--parent',parent,'--runtime-root',runtime])
            self.assertEqual(old_status['status'],'retired')
            no_base=ssh(['test','!','-e',str(root/'cells'/bound_cell)])
            self.assertEqual(no_base.returncode,0,no_base.stderr.decode())
            self.assertTrue(invoke(['python3',helper,'audit','--parent',parent,'--cell',bound_cell])['valid'])
            self.assertEqual(invoke(['python3',helper,'openclaw-destroy','--parent',parent,'--runtime-root',runtime])['cleanup'],'already-complete')
            destroyed.add(bound_cell)
            proof['abandoned_bound_root_opportunistically_swept']=True
            proof['cleanup_receipts_valid']=True
            proof['passed']=True
        finally:
            for cell in cells:
                if cell not in destroyed:
                    try: destroy(cell)
                    except Exception: pass
            cleanup="import pathlib,shutil,sys;p=pathlib.Path(sys.argv[1]);assert p.parent==pathlib.Path('/work/crabbox') and p.name.startswith('cg-two-plane-');shutil.rmtree(p);assert not p.exists()"
            removed=ssh(['python3','-I','-c',cleanup,str(root)],timeout=40)
            self.assertEqual(removed.returncode,0,removed.stderr.decode())
            proof['disposable_root_removed']=True
        PROOF_OUT.write_text(json.dumps(proof,indent=2,sort_keys=True)+'\n')
        print(json.dumps(proof,sort_keys=True))


if __name__=='__main__': unittest.main()
