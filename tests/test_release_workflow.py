from __future__ import annotations

from contextlib import redirect_stdout
from copy import deepcopy
import io
import json
from pathlib import Path
import unittest
from urllib.error import HTTPError

from scripts.release_contract import (RETRY_DELAYS, ContractError, read_remote,
                                      validate_contract, validate_shared_reference)

ROOT = Path(__file__).resolve().parents[1]


class ReleaseWorkflowTests(unittest.TestCase):
    def setUp(self):
        self.example = json.loads((ROOT / 'tests/fixtures/organization-release/contract-example.json').read_text())

    def validate(self):
        return validate_contract(*(self.example[name] for name in ('caller', 'compute', 'publisher')))

    def test_accepts_shared_pin_on_main_history(self):
        pin = 'a' * 40
        for status in ('identical', 'ahead'):
            with self.subTest(status=status):
                validate_shared_reference(pin, {
                    'status': status, 'base_commit': {'sha': pin},
                    'merge_base_commit': {'sha': pin},
                })

    def test_rejects_readable_but_unmerged_shared_pin(self):
        pin = 'a' * 40
        for status in ('behind', 'diverged'):
            with self.subTest(status=status):
                with self.assertRaisesRegex(ContractError, 'main history'):
                    validate_shared_reference(pin, {
                        'status': status, 'base_commit': {'sha': pin},
                        'merge_base_commit': {'sha': 'b' * 40},
                    })

    def test_rejects_ambiguous_or_mismatched_shared_ancestry(self):
        pin = 'a' * 40
        for response in ({}, {'status': 'identical'},
                         {'status': 'identical', 'base_commit': {'sha': 'b' * 40},
                          'merge_base_commit': {'sha': pin}}):
            with self.subTest(response=response):
                with self.assertRaisesRegex(ContractError, 'main history'):
                    validate_shared_reference(pin, response)

    def test_remote_check_waits_out_an_outage_but_not_a_refusal(self):
        def opener(*codes):
            answers = iter(codes)

            def open_(request, timeout):
                code = next(answers)
                if code != 200:
                    raise HTTPError('https://example.com', code, 'no', {}, None)
                return io.BytesIO(b'contract')
            return open_

        for codes, waits in (((200,), []), ((503, 502, 200), [5, 15])):
            with self.subTest(codes=codes), redirect_stdout(io.StringIO()):
                slept = []
                self.assertEqual(b'contract', read_remote('x', opener(*codes), slept.append))
                self.assertEqual(waits, slept)
        for codes, waits in (((404,), []), ((503,) * 5, list(RETRY_DELAYS))):
            with self.subTest(codes=codes), redirect_stdout(io.StringIO()):
                slept = []
                with self.assertRaises(HTTPError):
                    read_remote('x', opener(*codes), slept.append)
                self.assertEqual(waits, slept)

    def test_accepts_permission_compatible_preflighted_release_contract(self):
        self.assertEqual(40, len(self.validate()))

    def test_rejects_original_callee_write_escalation(self):
        self.example['compute']['jobs']['compute']['permissions']['contents'] = 'write'
        with self.assertRaisesRegex(ContractError, 'beyond its caller'):
            self.validate()

    def test_rejects_write_enabled_version_calculator(self):
        steps = self.example['compute']['jobs']['compute']['steps']
        next(s for s in steps if s.get('id') == 'version')['with']['dry_run'] = 'false'
        with self.assertRaisesRegex(ContractError, 'may write'):
            self.validate()

    def test_rejects_bypassing_preflight(self):
        self.example['caller']['jobs']['release']['needs'] = ['compute-version']
        with self.assertRaisesRegex(ContractError, 'bypasses preflight'):
            self.validate()

    def test_rejects_missing_shared_output(self):
        del self.example['compute']['on']['workflow_call']['outputs']['candidate-sha']
        with self.assertRaisesRegex(ContractError, 'missing required outputs'):
            self.validate()

    def test_rejects_missing_required_publisher_input(self):
        del self.example['caller']['jobs']['release']['with']['artifact-id']
        with self.assertRaisesRegex(ContractError, 'missing required'):
            self.validate()

    def test_rejects_mutable_or_mismatched_shared_pins(self):
        for pin in ('main', 'b' * 40):
            with self.subTest(pin=pin):
                original = deepcopy(self.example)
                self.example['caller']['jobs']['release']['with']['automation-sha'] = pin
                with self.assertRaisesRegex(ContractError, 'pin differs'):
                    self.validate()
                self.example = original

    def test_rejects_download_from_a_different_run(self):
        step = next(s for s in self.example['publisher']['jobs']['publish']['steps']
                    if s.get('uses', '').startswith('actions/download-artifact@'))
        step['with']['run-id'] = '123'
        with self.assertRaisesRegex(ContractError, 'another run'):
            self.validate()

    def test_rejects_unbound_build_and_artifact_inputs(self):
        cases = [('candidate-sha', 'main'), ('artifact-id', '123'), ('inventory-sha256', 'f' * 64)]
        for name, value in cases:
            with self.subTest(name=name):
                original = deepcopy(self.example)
                self.example['caller']['jobs']['release']['with'][name] = value
                with self.assertRaisesRegex(ContractError, 'not bound'):
                    self.validate()
                self.example = original

    def test_rejects_insufficient_recovery_retention(self):
        step = next(s for s in self.example['caller']['jobs']['preflight']['steps']
                    if s.get('uses', '').startswith('actions/upload-artifact@'))
        step['with']['retention-days'] = 1
        with self.assertRaisesRegex(ContractError, 'recovery window'):
            self.validate()


if __name__ == '__main__':
    unittest.main()
