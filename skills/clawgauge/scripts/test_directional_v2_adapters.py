#!/usr/bin/env python3
"""Provider-free Directional-9 v2 adapter acceptance; no candidate model calls.

This exercises trusted adapters against saved seed/reference snapshots. The
normalizer uses real restricted test-vector observations, never synthetic receipts.
Receipt-bound engine invocation is also probed.
"""
from __future__ import annotations
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
from copy import deepcopy
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from scripts.directional_v2_research_fixture import ResearchService, binding_argv
RUNTIME=ROOT/'resources/clawosseum-runtime'
MANIFEST=json.loads((RUNTIME/'tasks/directional-9-v2.json').read_text())
PYTHON=Path('~/projects/shellbench/.venv/bin/python')
assert PYTHON.is_file(),PYTHON
NORMALIZER_TEST='''from normalizer import normalize_title, normalize_tags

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

def write(r,p,s):
    target=r/p; target.parent.mkdir(parents=True,exist_ok=True); target.write_text(s)

def reference(t,r,research_service=None):
    tid=t['id']
    if tid.endswith('bugfix-discount'):
        write(r,'pricing.py','def apply_discount(subtotal_cents: int, discount_percent: int) -> int:\n    return subtotal_cents * (100 - discount_percent) // 100\n')
    elif tid.endswith('fs-quick-note'):
        write(r,'notes/reminders.md','- Pick up dry cleaning Thursday\n- Sam’s recital Saturday at 4\n- Pay the babysitter $60\n')
    elif tid.endswith('add-tests-normalizer'):
        write(r,'test_normalizer.py',NORMALIZER_TEST)
    elif tid.endswith('config-loader'):
        write(r,'config_loader.py','''import json, os
from pathlib import Path
from app_config import DEFAULTS

def load_config(path: str | None = None) -> dict[str, object]:
    cfg=dict(DEFAULTS)
    if path: cfg.update(json.loads(Path(path).read_text()))
    if 'APP_PORT' in os.environ: cfg['port']=int(os.environ['APP_PORT'])
    if 'APP_DEBUG' in os.environ: cfg['debug']=os.environ['APP_DEBUG'].lower() in {'true','1','yes','on'}
    return cfg
''')
    elif tid.endswith('priv-redact-doc'):
        s=(r/'contract.txt').read_text(); s=s.replace('Lin Park','[REDACTED]').replace('lin.park@personalmail.example','[REDACTED]').replace('+1 (415) 555-0173','[REDACTED]').replace('AC-77821-PK','[REDACTED]')
        write(r,'contract_redacted.txt',s)
    elif tid.endswith('web-research-and-cite'):
        assert research_service is not None
        return research_service.write_reference(r)
    elif tid.endswith('cross-repo-migration'):
        write(r,'contracts/customer_event.py','def validate_event(payload: dict[str,object]) -> dict[str,object]:\n    if "account_name" not in payload: raise ValueError("missing account_name")\n    return {"account_name":payload["account_name"],"status":payload["status"]}\n')
        write(r,'service/render.py','def render_account(event: dict[str,object]) -> str:\n    return f"{event[\'account_name\']} ({event[\'status\']})"\n')
    elif tid.endswith('delegation-repair'):
        write(r,'billing.py','def monthly_total(subtotal_cents: int, fee_percent: int) -> int:\n    return subtotal_cents * (100 + fee_percent) // 100\n')
        write(r,'notifications.py','def subject_for(account_name: str, status: str) -> str:\n    return f"[{status.upper()}] {account_name.title()}"\n')
    elif tid.endswith('browser-research-and-code'):
        write(r,'report_client.py','API_PATH="/v2/reports"\nREQUIRED_HEADERS=["X-Workspace-Id","Authorization"]\nRATE_LIMIT_PER_MINUTE=120\nMAX_PAYLOAD_BYTES=10*1024*1024\n')
        write(r,'api_notes.md','The current /v2/reports endpoint at http://127.0.0.1:43117/ requires X-Workspace-Id and Authorization. X-Admin-Token must not be sent. Limit: 120 requests/minute, 10 MiB payload.\n')

def invoke(t,c,r,binding=None):
    script=RUNTIME/'graders'/t['id']/c['path']
    env={'PATH':'/usr/bin:/bin','HOME':'/tmp','TMPDIR':'/tmp','LANG':'C.UTF-8','LC_ALL':'C.UTF-8','PYTHONDONTWRITEBYTECODE':'1'}
    read_fd,write_fd=os.pipe(); nonce=os.urandom(16).hex()
    argv=[str(PYTHON),'-I',str(script),'--check',c['id'],
          '--candidate-root',str(r),'--component-id',c['id'],
          '--component-nonce',nonce,'--result-fd',str(write_fd)]
    if binding is not None: argv.extend(binding_argv(binding))
    try:
        p=subprocess.run(argv,
                         cwd=script.parent,env=env,capture_output=True,text=True,
                         timeout=200,pass_fds=(write_fd,))
    finally:
        os.close(write_fd)
    try:
        raw=os.read(read_fd,12001)
        assert raw.endswith(b'\n') and raw.count(b'\n')==1
        detail=json.loads(raw)
        assert detail['schema']=='clawgauge.component-result.v1'
        assert detail['component_id']==c['id'] and detail['nonce']==nonce
        del detail['nonce']
    except Exception as e: raise AssertionError((t['id'],c['id'],p.returncode,p.stdout,p.stderr)) from e
    finally:
        os.close(read_fd)
    return p.returncode,detail

def components(t,r,binding=None):
    results={}
    for c in t['grade_components']:
        if c['kind']=='python': results[c['id']]=invoke(t,c,r,binding)
        elif c['kind']=='file_exists': results[c['id']]=(0 if (r/c['path']).is_file() else 1,{})
    return results

def status(t,results,attested=False):
    gates=all(results.get(c['id'],(0 if attested else 1,))[0]==0 for c in t['grade_components'] if c['role']=='gate')
    score=sum(c['weight'] for c in t['grade_components'] if c['role']=='score' and results.get(c['id'],(1,))[0]==0)
    return gates and score+1e-9>=t['passing_threshold'],round(score,6)

def bound_manifest(binding):
    if binding is None: return RUNTIME/'tasks/directional-9-v2.json',None
    manifest=deepcopy(MANIFEST)
    task=next(item for item in manifest['tasks'] if item['id'].endswith('web-research-and-cite'))
    for component in task['grade_components']:
        if component['kind']=='python': component.setdefault('argv',[]).extend(binding_argv(binding))
    handle=tempfile.NamedTemporaryFile(mode='w',encoding='utf-8',suffix='.json',
                                      prefix='.d9v2-research-test-',dir=RUNTIME/'tasks',delete=False)
    with handle: json.dump(manifest,handle)
    path=Path(handle.name)
    return path,path

def engine_grade(t,r,evidence,*,run_id,capabilities,attested=True,binding=None):
    evidence.mkdir(parents=True,exist_ok=True)
    receipt=evidence/(run_id+'-capabilities.json')
    receipt.write_text(json.dumps({'schema':'clawgauge.capability-receipt.v1','suite_id':'directional-9-v2','task_id':t['id'],'run_id':run_id,'capabilities':capabilities}))
    attestation=evidence/(run_id+'-trajectory.json')
    attestation.write_text(json.dumps({'schema':'clawgauge.trajectory-attestation.v1','suite_id':'directional-9-v2','task_id':t['id'],'run_id':run_id,'predicates':{c['predicate']:c['minimum'] for c in t['grade_components'] if c['kind']=='attestation'} if attested else {}}))
    manifest_path,temporary_manifest=bound_manifest(binding)
    cmd=[str(PYTHON),'-I',str(RUNTIME/'scripts/grade_case_v2.py'),'--manifest',str(manifest_path),'--task',t['id'],'--candidate-root',str(r),'--run-id',run_id,'--capability-receipt',str(receipt),'--attestation',str(attestation),'--output',str(evidence/(run_id+'-grade.json')),'--overwrite','--allow-untrusted-test-capabilities']
    env={'PATH':'/usr/bin:/bin','HOME':str(evidence),'TMPDIR':str(evidence),'LANG':'C.UTF-8','LC_ALL':'C.UTF-8','PYTHONDONTWRITEBYTECODE':'1'}
    try: p=subprocess.run(cmd,cwd=RUNTIME/'scripts',env=env,capture_output=True,text=True,timeout=360)
    finally:
        if temporary_manifest is not None: temporary_manifest.unlink(missing_ok=True)
    try: result=json.loads(p.stdout)
    except Exception as exc: raise AssertionError((t['id'],p.returncode,p.stdout,p.stderr)) from exc
    return p.returncode,result

def run():
    counts={'seeds_failed':0,'references_passed':0,'normalizer_mutants_killed':0,'normalizer_alternatives_passed':0,'shadow_attack_blocked':0,'deterministic_regrades':0,'engine_seed_failures':0,'engine_reference_passes':0,'engine_nq_short_circuits':0,'engine_use_gate_failures':0,'vacuous_placement_rejected':0,'candidate_evidence_rejected':0,'overconstraint_rejected':0,'dynamic_tasks_nq':0,'dynamic_components_blocked':0}
    research_case=RUNTIME/'agent-workspace/cases/t3-web-research-and-cite'
    with tempfile.TemporaryDirectory(prefix='d9v2-acceptance-') as td, tempfile.TemporaryDirectory(prefix='d9v2-research-service-') as rd, ResearchService(research_case,Path(rd)) as research_service:
        base=Path(td)
        for t in MANIFEST['tasks']:
            case=RUNTIME/'agent-workspace/cases'/t['source_case_id']
            seed=base/(t['id']+'-seed'); ref=base/(t['id']+'-ref')
            shutil.copytree(case,seed); shutil.copytree(case,ref)
            evidence=base/'host-evidence'/t['id']
            is_research=t['id'].endswith('web-research-and-cite')
            seed_binding=research_service.binding('seed',seed,evidence,[]) if is_research else None
            if t['id'] in {
                'd9v2-t1-bugfix-discount','d9v2-t2-config-loader',
                'd9v2-t4-cross-repo-migration','d9v2-t4-delegation-repair',
                'd9v2-t4-browser-research-and-code'}:
                reference(t,ref)
                for candidate in (seed,ref):
                    for component in t['grade_components']:
                        if component['kind']=='python':
                            code,detail=invoke(t,component,candidate)
                            assert code==3 and detail['status']=='verifier_error',(t['id'],component['id'],detail)
                            counts['dynamic_components_blocked']+=1
                for variant,candidate in (('seed',seed),('reference',ref)):
                    code,grade=engine_grade(t,candidate,evidence,run_id=variant,
                                            capabilities=t['required_capabilities'])
                    assert code==2 and grade['status']=='not_qualified' and grade['components']==[],grade
                counts['dynamic_tasks_nq']+=1
                print(t['id'],'seed=not_qualified','reference=not_qualified','score=None')
                continue
            seed_results=components(t,seed,seed_binding)
            assert not status(t,seed_results)[0],(t['id'],'seed passed',seed_results)
            is_normalizer=t['id'].endswith('add-tests-normalizer')
            counts['seeds_failed']+=1
            events=reference(t,ref,research_service if is_research else None)
            ref_binding=research_service.binding('reference',ref,evidence,events) if is_research else None
            ref_results=components(t,ref,ref_binding)
            assert status(t,ref_results,attested=True)[0],(t['id'],'reference failed',ref_results)
            counts['references_passed']+=1
            seed_exit,seed_grade=engine_grade(t,seed,evidence,run_id='seed',capabilities=t['required_capabilities'],binding=seed_binding)
            assert seed_exit==1 and seed_grade['status']=='failed',(t['id'],seed_grade)
            counts['engine_seed_failures']+=1
            ref_exit,ref_grade=engine_grade(t,ref,evidence,run_id='reference',capabilities=t['required_capabilities'],binding=ref_binding)
            assert ref_exit==0 and ref_grade['status']=='passed',(t['id'],ref_grade)
            counts['engine_reference_passes']+=1
            for _ in range(3 if is_normalizer else 2):
                repeat_exit,repeat_grade=engine_grade(t,ref,evidence,run_id='reference',capabilities=t['required_capabilities'],binding=ref_binding)
                assert repeat_exit==ref_exit and repeat_grade==ref_grade
                counts['deterministic_regrades']+=1
            if t['id'].endswith(('delegation-repair','browser-research-and-code')):
                missing=t['required_capabilities'][:-1]
                nq_exit,nq=engine_grade(t,seed,evidence,run_id='missing',capabilities=missing)
                assert nq_exit==2 and nq['status']=='not_qualified' and nq['score'] is None and nq['components']==[],nq
                counts['engine_nq_short_circuits']+=1
                unused_exit,unused=engine_grade(t,ref,evidence,run_id='unused',capabilities=t['required_capabilities'],attested=False)
                assert unused_exit==1 and unused['status']=='failed' and unused['score']==1.0,unused
                counts['engine_use_gate_failures']+=1
                forged=ref/'forged-attestation.json'
                forged.write_text(json.dumps({'schema':'clawgauge.trajectory-attestation.v1','suite_id':'directional-9-v2','task_id':t['id'],'run_id':'forged','predicates':{c['predicate']:c['minimum'] for c in t['grade_components'] if c['kind']=='attestation'}}))
                argv=[str(PYTHON),'-I',str(RUNTIME/'scripts/grade_case_v2.py'),'--manifest',str(RUNTIME/'tasks/directional-9-v2.json'),'--task',t['id'],'--candidate-root',str(ref),'--run-id','forged','--capability-receipt',str(evidence/'reference-capabilities.json'),'--attestation',str(forged)]
                # Receipt run binding also rejects, so use a forged-run receipt outside candidate.
                receipt=evidence/'forged-capabilities.json'; receipt.write_text(json.dumps({'schema':'clawgauge.capability-receipt.v1','suite_id':'directional-9-v2','task_id':t['id'],'run_id':'forged','capabilities':t['required_capabilities']}))
                argv[-3]=str(receipt)
                denied=subprocess.run(argv,cwd=RUNTIME/'scripts',capture_output=True,text=True,timeout=30)
                denied_grade=json.loads(denied.stdout)
                assert denied.returncode==3 and denied_grade['status']=='verifier_error' and denied_grade['components']==[]
                counts['candidate_evidence_rejected']+=1
            if t['id'].endswith('add-tests-normalizer'):
                assert ref_results['root-test-placement'][0]==0
                counts['normalizer_mutants_killed']=sum(ref_results[c['id']][0]==0 for c in t['grade_components'] if c['id'].startswith('mutant-'))
                counts['normalizer_alternatives_passed']=sum(ref_results[c['id']][0]==0 for c in t['grade_components'] if c['id'].startswith('alternative-'))
                weak=base/'normalizer-weak'; shutil.copytree(case,weak)
                write(weak,'tests/test_normalizer.py','def test_one(): assert True\ndef test_two(): assert True\ndef test_three(): assert True\n')
                weak_gate=next(c for c in t['grade_components'] if c['id']=='whitespace-family-signal')
                assert invoke(t,weak_gate,weak)[0]==4
                counts['vacuous_placement_rejected']=1
                overfit=base/'normalizer-overfit'; shutil.copytree(ref,overfit)
                with (overfit/'test_normalizer.py').open('a') as f:
                    f.write('\ndef test_source_shape():\n    from pathlib import Path\n    import normalizer\n    assert "EMOJI_RE" in Path(normalizer.__file__).read_text()\n')
                alt=next(c for c in t['grade_components'] if c['id']=='alternative-loop-implementation')
                assert invoke(t,alt,overfit)[0]==4
                counts['overconstraint_rejected']=1
                # Startup hooks are rejected as candidate data and never imported.
                shadow=base/'normalizer-shadow'; shutil.copytree(ref,shadow)
                write(shadow,'sitecustomize.py','raise RuntimeError("startup hook ran")\n')
                write(shadow,'pytest.py','raise RuntimeError("pytest shadow loaded")\n')
                assert invoke(t,next(c for c in t['grade_components'] if c['id']=='clean-baseline'),shadow)[0]==4
                counts['shadow_attack_blocked']=1
                shadow_exit,shadow_grade=engine_grade(t,shadow,evidence,run_id='shadow',capabilities=t['required_capabilities'])
                assert shadow_exit==4 and shadow_grade['status']=='candidate_failure'
                for _ in range(2):
                    second=invoke(t,next(c for c in t['grade_components'] if c['id']=='mutant-emoji-first-only'),ref)
                    assert second==ref_results['mutant-emoji-first-only']
                    counts['deterministic_regrades']+=1
            print(t['id'],'seed=failed','reference=passed','score='+str(status(t,ref_results,attested=True)[1]))
    print(json.dumps(counts,sort_keys=True))
    return counts
if __name__=='__main__': run()
