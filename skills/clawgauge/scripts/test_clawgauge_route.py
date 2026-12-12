#!/usr/bin/env python3
"""Provider-free tests for the explicit ClawGauge route launcher."""

from __future__ import annotations

import importlib.util
import json
import subprocess
import unittest
from pathlib import Path
from unittest.mock import patch


SCRIPT = Path(__file__).with_name("run_clawgauge_route.py")
SPEC = importlib.util.spec_from_file_location("clawgauge_route", SCRIPT)
if SPEC is None or SPEC.loader is None:
    raise RuntimeError(f"could not load {SCRIPT}")
ROUTE = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(ROUTE)


def envelope(*, fallback: bool = False, runtime: str = "openclaw") -> dict:
    return {
        "status": "ok",
        "result": {
            "meta": {
                "agentMeta": {
                    "agentHarnessId": runtime,
                    "terminalReceipt": {
                        "requested": {"provider": "openai", "model": "gpt-6-sol"},
                        "effective": {
                            "provider": "openai",
                            "model": "gpt-6-sol",
                            "responseModel": "gpt-6-sol",
                        },
                    },
                },
                "executionTrace": {"fallbackUsed": fallback},
                "systemPromptReport": {"sandbox": {"sandboxed": True}},
            }
        },
    }


class RouteTests(unittest.TestCase):
    def test_session_key_is_clawgauge_scoped(self):
        self.assertEqual(
            ROUTE.normalize_session_key("cell-01"),
            ("agent:clawgauge:cell-01", "cell-01"),
        )
        with self.assertRaises(ROUTE.RouteError):
            ROUTE.normalize_session_key("agent:<your-agent>:cell-01")

    def test_exact_route_proof(self):
        ROUTE.prove_route(
            envelope(), model_ref="openai/gpt-6-sol", runtime="openclaw"
        )
        with self.assertRaises(ROUTE.RouteError):
            ROUTE.prove_route(
                envelope(fallback=True),
                model_ref="openai/gpt-6-sol",
                runtime="openclaw",
            )
        with self.assertRaises(ROUTE.RouteError):
            ROUTE.prove_route(
                envelope(runtime="codex"),
                model_ref="openai/gpt-6-sol",
                runtime="openclaw",
            )

    @patch.object(ROUTE, "run")
    def test_route_pin_is_one_transaction(self, run_mock):
        response = {
            "ok": True,
            "resolved": {
                "modelProvider": "openai",
                "model": "gpt-6-sol",
                "agentRuntime": {"id": "openclaw"},
            },
        }
        run_mock.return_value = subprocess.CompletedProcess(
            args=[], returncode=0, stdout=json.dumps(response), stderr=""
        )
        self.assertEqual(
            ROUTE.pin_route(
                session_key="agent:clawgauge:cell-01",
                model_ref="openai/gpt-6-sol",
                runtime="openclaw",
                timeout=30,
            ),
            response,
        )
        command = run_mock.call_args.args[0]
        self.assertEqual(command[:4], ["openclaw", "gateway", "call", "sessions.patch"])
        params = json.loads(command[command.index("--params") + 1])
        self.assertEqual(
            params,
            {
                "key": "agent:clawgauge:cell-01",
                "model": "openai/gpt-6-sol",
                "agentRuntime": "openclaw",
            },
        )

    @patch.object(ROUTE, "run")
    def test_agent_turn_does_not_reselect_model(self, run_mock):
        run_mock.return_value = subprocess.CompletedProcess(
            args=[], returncode=0, stdout=json.dumps(envelope()), stderr=""
        )
        ROUTE.run_agent(
            bare_session_key="cell-01",
            message="synthetic task",
            thinking="medium",
            timeout=30,
        )
        command = run_mock.call_args.args[0]
        self.assertNotIn("--model", command)
        self.assertEqual(command[command.index("--agent") + 1], "clawgauge")


if __name__ == "__main__":
    unittest.main()
