"""File-only regression tests. All inputs and test reports are synthetic."""
import copy
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import new_system as ns


class Handoff(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.source = self.root / 'fixture.txt'
        self.source.write_text('synthetic input', encoding='utf-8')
        self.out = self.root / 'plan'
        ns.initialize('fixture', [self.source], self.out)
        self.path = self.out / 'adaptation.json'
        self.record = ns.read(self.path)

    def artifact(self, name, content):
        path = self.out / name
        path.write_text(content, encoding='utf-8')
        return {'path': name, 'sha256': ns.sha(path)}

    def audit(self):
        ns.write(self.path, self.record)
        result = ns.check(self.path)
        self.assertIs(result['runtime_authorized'], False)
        return result

    def cli(self, expected):
        ns.write(self.path, self.record)
        process = subprocess.run(
            [sys.executable, '-B', ns.__file__, 'check', str(self.path)],
            capture_output=True, text=True, encoding='utf-8')
        self.assertEqual(process.returncode, expected, process.stdout + process.stderr)
        result = json.loads(process.stdout)
        self.assertIs(result['runtime_authorized'], False)
        return result

    def bind_report(self, content):
        evidence = self.artifact('verification.json', content)
        for row in self.impl['coverage']:
            row['evidence'] = evidence.copy()

    def setup_plan(self, keep_templates=False):
        for i, ref in enumerate([self.record['assessment'], *self.record['cards'].values()]):
            path = self.out / ref['path']
            if not keep_templates:
                path.write_text('Synthetic assessment or plan %s' % i, encoding='utf-8')
            ref['sha256'] = ns.sha(path)
        self.record['configuration'] = self.artifact('parameters.json', '{"a/b~":[5,false],"x":null}')
        result = self.audit()
        self.record['parameter_decisions'] = [
            dict(pointer=key, value_sha256=value, origin='new_decision',
                 scope_sha256=result['expected_scope_sha256'],
                 decision_context_sha256=result['expected_decision_context_sha256'],
                 source='fixture', rationale='file check', validation='test',
                 failure_action='stop') for key, value in result['expected_value_sha256'].items()]
        self.impl = self.record['implementation']
        self.impl.update(status='adapted', files=[self.artifact('mock.py', '# revision 1')])
        context = self.audit()['expected_implementation_context_sha256']
        fields = {k: 'mock.consume' for k in result['expected_value_sha256']}
        self.impl['coverage'] = [dict(pointer=k, consumer=v, context_sha256=context)
                                 for k, v in fields.items()]
        self.report = dict(schema='md-static-verification-1', context_sha256=context,
                           passed=True, tests_run=1, failures=[], errors=[], forbidden_calls=[],
                           tests=[dict(name='fixture', passed=True, fields=fields)])
        self.bind_report(json.dumps(self.report))

    def test_init_and_existing_directory(self):
        self.assertIsNone(self.record['configuration'])
        self.assertFalse(self.cli(2)['static_handoff_complete'])
        with self.assertRaises(ValueError):
            ns.initialize('other', [self.source], self.out)

    def test_complete_report_is_not_authorization(self):
        self.setup_plan()
        result = self.cli(0)
        self.assertEqual(set(result['expected_value_sha256']), {'/a~1b~0/0', '/a~1b~0/1', '/x'})
        for key in ('file_bindings_complete', 'static_evidence_passed', 'static_handoff_complete'):
            self.assertIs(result[key], True)

    def test_refreshed_label_cannot_reuse_old_report(self):
        self.setup_plan()
        self.impl['files'][0] = self.artifact('mock.py', '# revision 2')
        mismatch = self.audit()
        self.assertFalse(mismatch['static_handoff_complete'])
        updated = mismatch['expected_implementation_context_sha256']
        for row in self.impl['coverage']:
            row['context_sha256'] = updated
        stale = self.cli(2)
        self.assertTrue(stale['file_bindings_complete'])
        self.assertFalse(stale['static_evidence_passed'])
        self.assertFalse(stale['static_handoff_complete'])

    def test_empty_invalid_or_legacy_evidence(self):
        self.setup_plan()
        for raw in ('', '  ', '{', 'null', '[]', '{"passed":true}', '{"passed":false,"passed":true}'):
            with self.subTest(raw=raw):
                self.bind_report(raw)
                self.assertFalse(self.audit()['static_handoff_complete'])
        self.impl['coverage'][0]['evidence'] = self.record['configuration']
        self.assertFalse(self.audit()['static_handoff_complete'])

    def test_failed_or_unsubstantiated_report(self):
        self.setup_plan()
        for change in [dict(schema='other'), dict(context_sha256='old'), dict(passed=False),
                       dict(passed=1), dict(tests_run=0), dict(tests_run=True), dict(tests_run=2),
                       dict(failures=['mismatch']), dict(errors=['failure']),
                       dict(forbidden_calls=['unexpected']), dict(tests=[]),
                       dict(tests=[None]), dict(skipped=1)]:
            with self.subTest(change=change):
                self.bind_report(json.dumps({**self.report, **change}))
                result = self.audit()
                self.assertFalse(result['static_handoff_complete'])
                self.assertFalse(result['static_evidence_passed'])
        self.bind_report(json.dumps({**self.report, 'passed':False}))
        self.assertTrue(self.cli(2)['file_bindings_complete'])

    def test_each_field_bound_to_test_and_consumer(self):
        self.setup_plan()
        for change in [dict(passed=False), dict(name=' '), dict(fields={}),
                       dict(fields={'/x':'mock.consume'}), dict(fields={'/other':'mock.consume'})]:
            report = copy.deepcopy(self.report)
            report['tests'][0].update(change)
            self.bind_report(json.dumps(report))
            self.assertFalse(self.audit()['static_handoff_complete'])
        self.bind_report(json.dumps(self.report))
        self.impl['coverage'][0]['consumer'] = 'other.consume'
        self.assertFalse(self.audit()['static_handoff_complete'])

    def test_invalid_unicode_field_still_returns_json_error(self):
        self.setup_plan()
        self.report['tests'][0]['fields']['/\ud800'] = 'mock.consume'
        self.bind_report(json.dumps(self.report, ensure_ascii=True))
        result = self.cli(2)
        self.assertFalse(result['static_handoff_complete'])
        self.assertTrue(result['evidence_issues'])

    def test_multiple_reports_require_correct_references(self):
        self.setup_plan()
        for i, row in enumerate(self.impl['coverage']):
            report = copy.deepcopy(self.report)
            report['tests'][0]['fields'] = {row['pointer']:row['consumer']}
            row['evidence'] = self.artifact('case%d.json' % i, json.dumps(report))
        self.assertTrue(self.audit()['static_handoff_complete'])
        rows = self.impl['coverage']
        rows[0]['evidence'] = rows[1]['evidence']
        self.assertFalse(self.audit()['static_handoff_complete'])

    def test_tampered_file_or_changed_B(self):
        self.setup_plan()
        (self.out / 'verification.json').write_text('changed', encoding='utf-8')
        self.assertFalse(self.audit()['file_bindings_complete'])
        self.bind_report(json.dumps(self.report))
        self.record['cards']['B'] = self.artifact('B.md', 'Changed plan')
        self.assertFalse(self.audit()['static_handoff_complete'])

    def test_no_evidence_does_not_invalidate_parameter_decisions(self):
        self.setup_plan()
        self.record['implementation'] = {'status':'unavailable', 'files':[], 'coverage':[]}
        result = self.audit()
        self.assertTrue(result['parameter_provenance_complete'])
        self.assertFalse(result['static_handoff_complete'])

    def test_unchanged_templates_do_not_pass(self):
        self.setup_plan(keep_templates=True)
        self.assertFalse(self.audit()['static_handoff_complete'])

    def test_missing_duplicate_and_changed_decisions(self):
        self.setup_plan()
        decisions = self.record['parameter_decisions']
        last = decisions.pop()
        self.assertFalse(self.audit()['parameter_provenance_complete'])
        decisions.extend([last, last])
        self.assertFalse(self.audit()['parameter_provenance_complete'])
        decisions.pop()
        last['origin'] = 'reassessed'
        self.assertFalse(self.audit()['parameter_provenance_complete'])
        last['previous_source'] = 'old fixture'
        self.assertTrue(self.audit()['static_handoff_complete'])
        self.source.write_text('new input', encoding='utf-8')
        self.assertFalse(self.audit()['parameter_provenance_complete'])


if __name__ == '__main__':
    unittest.main()
