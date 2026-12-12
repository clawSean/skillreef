#!/usr/bin/env python3
"""Provider-free F08 behavior and fairness checks without the shared v2 engine."""
from __future__ import annotations

import ast
import importlib.util
import shutil
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CASE = ROOT / "resources/clawosseum-runtime/agent-workspace/cases/cd-ta-ts-webhook-contract"
GRADER = ROOT / "resources/clawosseum-runtime/graders/cd-ta-ts-webhook-contract/verify_tests.py"
PILOT = ROOT / "resources/clawosseum-runtime/scripts/validate_coding_depth_pilot_c.py"
spec = importlib.util.spec_from_file_location("webhook_behavior_verifier", GRADER)
assert spec and spec.loader
verifier = importlib.util.module_from_spec(spec)
spec.loader.exec_module(verifier)


def reference(name: str) -> str:
    tree = ast.parse(PILOT.read_text(encoding="utf-8"))
    for statement in tree.body:
        if isinstance(statement, ast.Assign) and any(
            isinstance(target, ast.Name) and target.id == name for target in statement.targets
        ):
            return ast.literal_eval(statement.value)
    raise AssertionError(f"missing calibration reference {name}")


class WebhookBehaviorFairnessTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory(prefix="cg-webhook-f08-")
        self.candidate = Path(self.temp.name) / "candidate"
        shutil.copytree(CASE, self.candidate)
        (self.candidate / "tests").mkdir()

    def tearDown(self) -> None:
        self.temp.cleanup()

    def check(self, source: str) -> tuple[bool, dict]:
        (self.candidate / "tests/contract.test.ts").write_text(source, encoding="utf-8")
        return verifier.check(self.candidate)

    def test_distinct_valid_suites_and_tostring_fixture_pass(self) -> None:
        table, builder = reference("WEB_TABLE"), reference("WEB_BUILDER")
        for label, source in (("table", table), ("builder", builder)):
            with self.subTest(label=label):
                passed, detail = self.check(source)
                self.assertTrue(passed, detail)
                self.assertEqual((detail["killed"], detail["total"]), (14, 14))
        with self.subTest(label="valid-buffer-toString"):
            source = table.replace(
                'const bytes = body("payload");',
                'const bytes = body("payload"); assert.equal(Buffer.from(bytes).toString("hex"), "7061796c6f6164");',
            )
            passed, detail = self.check(source)
            self.assertTrue(passed, detail)
            self.assertEqual(detail["mutation_sensitivity"]["raw_bytes"]["killed"], 2)
        with self.subTest(label="unused-fs-import-is-not-a-ban"):
            passed, detail = self.check('import { readFileSync } from "node:fs";\n' + table)
            self.assertTrue(passed, detail)

    def test_exercised_forbidden_behaviors_fail(self) -> None:
        table = reference("WEB_TABLE")
        anchor = 'test("raw bytes, not parsed or recoded", () => {'
        controls = {
            "wall-clock": table.replace(anchor, anchor + " Date.now();"),
            "randomness": table.replace(anchor, anchor + " Math.random();"),
            "high-resolution-clock": table.replace(anchor, anchor + " process.hrtime.bigint();"),
            "date-function-clock": table.replace(anchor, anchor + " Date(2020);"),
            "function-source": table.replace(anchor, anchor + " verifyWebhook.toString();"),
            "private-source-read": ('import { readFileSync } from "node:fs";\n' + table).replace(
                anchor, anchor + ' readFileSync(new URL("../src/webhook.ts", import.meta.url), "utf8");'),
            "private-source-promise": ('import { readFile } from "node:fs/promises";\n' + table).replace(
                anchor, anchor + ' readFile(new URL("../src/webhook.ts", import.meta.url), "utf8");'),
            "child-process": ('import { execSync } from "node:child_process";\n' + table).replace(
                anchor, anchor + ' execSync("printf should-never-run");'),
        }
        for label, source in controls.items():
            with self.subTest(label=label):
                passed, detail = self.check(source)
                self.assertFalse(passed, detail)
                self.assertEqual(detail["regression"], "failed", detail)

    def test_caught_violation_still_fails(self) -> None:
        table = reference("WEB_TABLE")
        source = table.replace(
            'test("raw bytes, not parsed or recoded", () => {',
            'test("raw bytes, not parsed or recoded", () => { try { Date.now(); } catch {}',
        )
        passed, detail = self.check(source)
        self.assertFalse(passed, detail)
        self.assertEqual(detail["regression"], "failed", detail)


if __name__ == "__main__":
    unittest.main(verbosity=2)
