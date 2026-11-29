import json
import pathlib
import re
import subprocess
import unittest

WORKFLOW = pathlib.Path('.github/workflows/jnibarger01-pr-review-merge.yml')
GATE_WORKFLOW_ID = 4242


def from_workflow(workflow_id):
    return {'workflowRun': {'workflow': {'databaseId': workflow_id}}}

class MergeGateChecks(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        workflow = WORKFLOW.read_text()
        cls.expressions = {}
        for name in ('pending_checks', 'failed_checks'):
            pattern = name + r'''="\$\(jq --arg own_check_id "\$own_check_id" --argjson own_workflow_id "\$own_workflow_id" '(.*?)' <<<"\$snapshot"\)"'''
            cls.expressions[name] = re.search(pattern, workflow, re.S).group(1)
        assert '                                    id\n' in workflow
        assert 'app { slug }' not in workflow

    def classify(self, nodes):
        snapshot = {'data': {'repository': {'pullRequest': {'commits': {'nodes': [{'commit': {'statusCheckRollup': {'contexts': {'nodes': nodes}}}}]}}}}}
        return tuple(int(subprocess.run(['jq', '--arg', 'own_check_id', 'self', '--argjson', 'own_workflow_id', str(GATE_WORKFLOW_ID), expr], input=json.dumps(snapshot), text=True, capture_output=True, check=True).stdout) for expr in self.expressions.values())

    def test_ignores_only_own_running_check(self):
        self.assertEqual((0, 0), self.classify([{'__typename': 'CheckRun', 'id': 'self', 'name': 'PR review and merge gate', 'status': 'IN_PROGRESS'}]))

    def test_same_name_failed_check_blocks(self):
        self.assertEqual((0, 1), self.classify([{'__typename': 'CheckRun', 'id': 'other', 'name': 'PR review and merge gate', 'status': 'COMPLETED', 'conclusion': 'FAILURE'}]))

    def test_pending_check_blocks(self):
        self.assertEqual((1, 0), self.classify([{'__typename': 'CheckRun', 'id': 'other', 'status': 'IN_PROGRESS'}]))

    def test_success_and_neutral_are_accepted(self):
        self.assertEqual((0, 0), self.classify([{'__typename': 'CheckRun', 'id': 'other', 'status': 'COMPLETED', 'conclusion': 'SUCCESS'}, {'__typename': 'CheckRun', 'id': 'third', 'status': 'COMPLETED', 'conclusion': 'NEUTRAL'}]))

    def test_legacy_failed_status_blocks(self):
        self.assertEqual((0, 1), self.classify([{'__typename': 'StatusContext', 'state': 'FAILURE'}]))

    def test_null_check_identity_is_not_exempt(self):
        self.assertEqual((0, 1), self.classify([{'__typename': 'CheckRun', 'id': None, 'status': 'COMPLETED', 'conclusion': 'FAILURE'}]))

    def test_earlier_failed_run_of_this_gate_is_ignored(self):
        # A previous attempt of this same workflow on the same head (failed,
        # timed out, or cancelled) must not block a re-evaluation.
        self.assertEqual((0, 0), self.classify([
            {'__typename': 'CheckRun', 'id': 'old1', 'name': 'PR review and merge gate', 'status': 'COMPLETED', 'conclusion': 'FAILURE', 'checkSuite': from_workflow(GATE_WORKFLOW_ID)},
            {'__typename': 'CheckRun', 'id': 'old2', 'name': 'PR review and merge gate', 'status': 'COMPLETED', 'conclusion': 'CANCELLED', 'checkSuite': from_workflow(GATE_WORKFLOW_ID)},
        ]))

    def test_earlier_running_run_of_this_gate_is_ignored(self):
        self.assertEqual((0, 0), self.classify([
            {'__typename': 'CheckRun', 'id': 'old', 'name': 'PR review and merge gate', 'status': 'IN_PROGRESS', 'checkSuite': from_workflow(GATE_WORKFLOW_ID)},
        ]))

    def test_same_name_check_from_other_workflow_blocks(self):
        self.assertEqual((0, 1), self.classify([
            {'__typename': 'CheckRun', 'id': 'imposter', 'name': 'PR review and merge gate', 'status': 'COMPLETED', 'conclusion': 'FAILURE', 'checkSuite': from_workflow(9999)},
        ]))

    def test_same_name_check_without_workflow_blocks(self):
        # e.g. a third-party app's check run with no workflow behind it
        self.assertEqual((1, 1), self.classify([
            {'__typename': 'CheckRun', 'id': 'a', 'name': 'PR review and merge gate', 'status': 'COMPLETED', 'conclusion': 'FAILURE', 'checkSuite': {'workflowRun': None}},
            {'__typename': 'CheckRun', 'id': 'b', 'name': 'PR review and merge gate', 'status': 'QUEUED'},
        ]))

    def test_other_check_from_gate_workflow_still_counts(self):
        # Only the gate job itself is exempt, not any job sharing its workflow.
        self.assertEqual((0, 1), self.classify([
            {'__typename': 'CheckRun', 'id': 'x', 'name': 'some other job', 'status': 'COMPLETED', 'conclusion': 'FAILURE', 'checkSuite': from_workflow(GATE_WORKFLOW_ID)},
        ]))


if __name__ == '__main__':
    unittest.main()
