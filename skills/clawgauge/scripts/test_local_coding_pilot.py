import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import isolated_practical_grader as grader
import run_local_coding_pilot as pilot

class LocalPilotTests(unittest.TestCase):
    def body(self):
        return {'model':'exact', 'choices':[{'finish_reason':'stop','message':{'content':'ok'}}],
                'usage':{'prompt_tokens':3,'completion_tokens':2,'total_tokens':5}}
    def test_exact_response(self):
        self.assertEqual(pilot.check_response(self.body(),'exact'),'ok')
    def test_route_mismatch(self):
        with self.assertRaises(ValueError): pilot.check_response(self.body(),'alias')
    def test_truncation(self):
        b=self.body();b['choices'][0]['finish_reason']='length'
        with self.assertRaises(pilot.OutputTruncated): pilot.check_response(b,'exact')
    def test_truncated_identity_still_enforced(self):
        b=self.body(); b['choices'][0]['finish_reason']='length'
        with self.assertRaisesRegex(ValueError, 'model mismatch'): pilot.check_response(b,'alias')
    def test_truncated_usage_still_enforced(self):
        b=self.body(); b['choices'][0]['finish_reason']='length'; b['usage']['total_tokens']=0
        with self.assertRaisesRegex(ValueError, 'usage inconsistency'): pilot.check_response(b,'exact')
    def test_cap(self):
        b=self.body();b['usage']['completion_tokens']=99999
        with self.assertRaises(ValueError): pilot.check_response(b,'exact')
    def test_missing_usage(self):
        b=self.body();b['usage']['prompt_tokens']=None
        with self.assertRaises(ValueError): pilot.check_response(b,'exact')
    def test_no_remote_or_wrong_port(self):
        for url in ('https://example.com/v1/models','http://127.0.0.1:443/v1/models','http://localhost:18464/v1/models'):
            with self.assertRaises(ValueError): pilot.request(url)
    def test_no_redirect(self):
        with self.assertRaises(ValueError): pilot.NoRedirect().redirect_request(None,None,None,None,None,None)
    def test_no_host_execution_fallback(self):
        with patch.object(grader.shutil,'which',return_value=None):
            self.assertEqual(grader.grade(None,None,None,None)['status'],'nq')
    def test_mounts_readonly_network_none(self):
        cmd=grader.command('container','unique','/tmp/export','/tmp/grader','verify.py')
        self.assertEqual(cmd[cmd.index('--network')+1],'none')
        self.assertEqual(cmd[cmd.index('--uid')+1],'65534')
        self.assertIn('--read-only',cmd)
        self.assertEqual(len([x for x in cmd if x.endswith(',readonly')]),2)
        self.assertIn('nproc=32:32',cmd)
    def test_links_rejected(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d);(p/'in').mkdir();(p/'in'/'link').symlink_to('/etc/passwd')
            with self.assertRaises(ValueError): grader.copy_regular(p/'in',p/'out')
    def test_hash_pinned_tasks(self):
        self.assertEqual([x.task['id'] for x in pilot.prepared()],pilot.TASKS)
    def test_image_drift(self):
        class Result: stdout=json.dumps([{'configuration':{'descriptor':{'digest':'changed'}}}])
        with patch.object(grader.subprocess,'run',return_value=Result()):
            with self.assertRaises(ValueError): grader.image_verified('container')

if __name__=='__main__': unittest.main()
