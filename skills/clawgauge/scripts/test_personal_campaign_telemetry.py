"""Synthetic-only telemetry, aggregation, and direct-account contract tests."""
from __future__ import annotations

import json
import hashlib
import hmac
import unittest

from scripts.personal_campaign_telemetry import (
    CLAUDE_COST_SEMANTICS, DIRECT_ROUTER, DIRECT_ROUTER_SHA256, admit_quota_state, aggregate_usage,
    bind_worker_usage, native_usage_summary, parse_claude_jsonl, validate_direct_claude_binding,
)


def line(event: dict) -> str:
    return json.dumps(event)


def cell(label: str, usage: dict | None, *, valid: bool = True, completion: str = "complete") -> dict:
    return {"cell_id": hashlib.sha256(label.encode()).hexdigest(), "usage": usage,
            "telemetry_valid": valid, "completion": completion}


class ClaudeJsonlTelemetryTests(unittest.TestCase):
    def test_complete_repeated_snapshots_cache_cost_and_rate_limit(self):
        secret = "PRIVATE-PROMPT-MUST-NOT-PERSIST"
        events = [
            {"type": "assistant", "session_id": "synthetic", "message": {"id": "m1", "content": secret,
             "usage": {"input_tokens": 10, "output_tokens": 2, "cache_creation_input_tokens": 2,
                       "cache_read_input_tokens": 1, "reasoning_tokens": 0}}},
            {"type": "assistant", "session_id": "synthetic", "message": {"id": "m1", "content": secret,
             "usage": {"input_tokens": 10, "output_tokens": 4, "cache_creation_input_tokens": 2,
                       "cache_read_input_tokens": 1, "reasoning_tokens": 0}}},
            {"type": "assistant", "session_id": "synthetic", "message": {"id": "m2", "content": secret,
             "usage": {"input_tokens": 6, "output_tokens": 3, "cache_creation_input_tokens": 0,
                       "cache_read_input_tokens": 0, "reasoning_tokens": 0}}},
            {"type": "rate_limit_event", "private": secret,
             "rate_limit_info": {"rateLimitType": "five_hour", "status": "allowed_warning",
             "resetsAt": "2026-09-30T20:00:00Z", "overageStatus": "not_allowed",
             "isUsingOverage": False}},
            {"type": "result", "subtype": "success", "result": secret, "total_cost_usd": 0.42,
             "usage": {"input_tokens": 16, "output_tokens": 7,
             "cache_creation_input_tokens": 2, "cache_read_input_tokens": 1,
             "reasoning_tokens": 0}},
        ]
        parsed = parse_claude_jsonl(map(line, events))
        usage = parsed["usage"]
        self.assertEqual(parsed["completion"], "complete")
        self.assertEqual((usage["input_tokens"], usage["output_tokens"], usage["total_tokens"]), (16, 7, 26))
        self.assertEqual((usage["cache_creation_tokens"], usage["cache_read_tokens"], usage["reasoning_tokens"]), (2, 1, 0))
        self.assertEqual(usage["cost_usd"], 0.42)
        self.assertEqual(usage["provider_reported_cost_usd"], 0.42)
        self.assertIsNone(usage["billed_cost_usd"])
        self.assertNotIn("billed_cost_usd", usage["observed_fields"])
        self.assertIn("api-equivalent-not-billed", usage["cost_semantics"])
        self.assertEqual(parsed["rate_limits"], [{
            "rate_limit_type": "five_hour", "status": "allowed_warning",
            "resets_at": "2026-09-30T20:00:00Z", "overage_status": "not_allowed",
            "is_using_overage": False,
        }])
        self.assertNotIn(secret, json.dumps(parsed))
        self.assertNotIn("synthetic", json.dumps(parsed))

    def test_missing_and_interrupted_are_not_zero(self):
        parsed = parse_claude_jsonl([line({"type": "assistant", "message": {
            "id": "m1", "usage": {"input_tokens": 3}}})])
        self.assertEqual(parsed["completion"], "interrupted")
        self.assertEqual(parsed["usage"]["input_tokens"], 3)
        for field in ("output_tokens", "total_tokens", "cache_read_tokens", "cost_usd"):
            self.assertIsNone(parsed["usage"][field])
        self.assertIsNone(parsed["usage"]["billed_cost_usd"])
        self.assertEqual(parsed["usage"]["cost_semantics"], "n/a")

    def test_explicit_zero_and_repeated_cumulative_result(self):
        result = {"type": "result", "subtype": "success", "total_cost_usd": 0,
            "usage": {"input_tokens": 0, "output_tokens": 0, "reasoning_tokens": 0,
                      "cache_creation_input_tokens": 0, "cache_read_input_tokens": 0}}
        parsed = parse_claude_jsonl([line(result), line(result)])
        usage = parsed["usage"]
        self.assertEqual(usage["status"], "observed")
        self.assertTrue(all(usage[field] == 0 for field in (
            "input_tokens", "output_tokens", "reasoning_tokens", "cache_creation_tokens",
            "cache_read_tokens", "total_tokens", "cost_usd")))
        self.assertEqual(usage["cost_provenance"], "claude-jsonl-result-total_cost_usd")
        self.assertIsNone(usage["billed_cost_usd"])

    def test_partial_messages_deduplicate_per_id_and_sum_distinct_messages(self):
        events = [
            {"type": "assistant", "message": {"id": "m1", "usage": {
                "input_tokens": 4, "output_tokens": 1, "cache_creation_input_tokens": 0,
                "cache_read_input_tokens": 2}}},
            {"type": "assistant", "message": {"id": "m1", "usage": {
                "input_tokens": 4, "output_tokens": 5, "cache_creation_input_tokens": 0,
                "cache_read_input_tokens": 2}}},
            {"type": "assistant", "message": {"id": "m2", "usage": {
                "input_tokens": 3, "output_tokens": 2, "cache_creation_input_tokens": 1,
                "cache_read_input_tokens": 0}}},
        ]
        parsed = parse_claude_jsonl(map(line, events))
        self.assertEqual(parsed["completion"], "interrupted")
        usage = parsed["usage"]
        self.assertEqual((usage["input_tokens"], usage["output_tokens"], usage["cache_creation_tokens"],
                          usage["cache_read_tokens"], usage["total_tokens"]), (7, 7, 1, 2, 17))
        self.assertIsNone(usage["reasoning_tokens"])

    def test_fail_closed_ambiguous_stream(self):
        cases = [
            [{"type": "assistant", "message": {"usage": {"input_tokens": 1}}}],
            [{"type": "assistant", "session_id": "a", "message": {"id": "1", "usage": {"input_tokens": 1}}},
             {"type": "result", "session_id": "b", "subtype": "success"}],
            [{"type": "result", "subtype": "success", "total_cost_usd": -1}],
            [{"type": "result", "subtype": "success"}, {"type": "result", "subtype": "error"}],
            [{"type": "rate_limit_event", "rate_limit_info": {"isUsingOverage": "false"}}],
            [{"type": "assistant", "message": {"id": "m1", "usage": {"input_tokens": 8}}},
             {"type": "result", "subtype": "success", "usage": {"input_tokens": 2}}],
        ]
        for events in cases:
            with self.subTest(events=events), self.assertRaises(ValueError):
                parse_claude_jsonl(map(line, events))

    def test_failed_result_retains_observed_usage_without_completion_claim(self):
        parsed = parse_claude_jsonl([line({"type": "result", "subtype": "error_during_execution",
            "usage": {"input_tokens": 5, "output_tokens": 2}, "total_cost_usd": 0.1})])
        self.assertEqual(parsed["completion"], "failed")
        self.assertEqual(parsed["usage"]["input_tokens"], 5)
        self.assertIsNone(parsed["usage"]["total_tokens"])

    def test_untrusted_rate_metadata_cannot_admit_quota_or_leak_labels(self):
        fake = parse_claude_jsonl([line({"type": "rate_limit_event", "rateLimitType": "five_hour",
                                                 "status": "allowed"})])
        self.assertEqual(fake["quota_admission"], {"outcome": "unknown", "authoritative": False})
        self.assertEqual(fake["quota_signal"], "review")
        for field in ("status", "rateLimitType", "overageStatus"):
            with self.subTest(field=field), self.assertRaisesRegex(ValueError, "unknown"):
                parse_claude_jsonl([line({"type": "rate_limit_event", field: "PRIVATE_PROMPT_TOKEN_ABC123"})])
        with self.assertRaisesRegex(ValueError, "invalid resetsAt"):
            parse_claude_jsonl([line({"type": "rate_limit_event", "resetsAt": "PRIVATE_PROMPT_TOKEN_ABC123"})])

    def test_quota_observer_requires_cell_and_stream_binding(self):
        parsed = parse_claude_jsonl([line({"type": "rate_limit_event", "rateLimitType": "five_hour",
                                           "status": "rejected", "overageStatus": "rejected"})])
        identity = hashlib.sha256(b"quota-cell").hexdigest()
        self.assertEqual(admit_quota_state(parsed, None, expected_cell_id=identity),
                         {"outcome": "unknown", "authoritative": False})
        launcher_receipt = hashlib.sha256(b"launcher-receipt").hexdigest()
        observer_pin = hashlib.sha256(b"observer-binary").hexdigest()
        test_key = b"synthetic-observer-test-key-at-least-32-bytes"
        observed = {"cell_id": identity, "stream_sha256": parsed["stream_sha256"],
                    "launcher_receipt_sha256": launcher_receipt, "observer_sha256": observer_pin,
                    "observation_source": "independent-per-invocation",
                    "quota_observation_source": "trusted-launcher-observer",
                    "quota_outcome": "stop", "notifications_sent": 0}
        payload = json.dumps(observed, sort_keys=True, separators=(",", ":")).encode()
        observed["mac_sha256"] = hmac.new(test_key, payload, hashlib.sha256).hexdigest()
        pins = {"expected_cell_id": identity, "expected_launcher_receipt_sha256": launcher_receipt,
                "expected_observer_sha256": observer_pin, "trusted_observer_key": test_key}
        self.assertEqual(admit_quota_state(parsed, observed, expected_cell_id=identity),
                         {"outcome": "unknown", "authoritative": False})
        self.assertEqual(admit_quota_state(parsed, observed, **pins),
                         {"outcome": "stop", "authoritative": True})
        for altered in (dict(observed, cell_id=hashlib.sha256(b"other").hexdigest()),
                        dict(observed, stream_sha256="0" * 64),
                        dict(observed, observation_source="active-registry-profile"),
                        dict(observed, notifications_sent=1),
                        dict(observed, quota_outcome="review"),
                        dict(observed, mac_sha256="0" * 64)):
            with self.subTest(altered=altered), self.assertRaises(ValueError):
                admit_quota_state(parsed, altered, **pins)

    def test_router_friendly_success_sentinel_is_quota_stop_without_zero_usage(self):
        sentinel = {"type": "result", "subtype": "success", "session_id": "claude-auth-router-rate-limit",
                    "router_friendly_rate_limit": True, "total_cost_usd": 0,
                    "usage": {"input_tokens": 0, "output_tokens": 0}}
        for variant in (sentinel, {key: value for key, value in sentinel.items() if key != "router_friendly_rate_limit"},
                        {key: value for key, value in sentinel.items() if key != "session_id"}):
            with self.subTest(variant=variant):
                parsed = parse_claude_jsonl([line(variant)])
                self.assertEqual(parsed["completion"], "quota_stopped")
                self.assertFalse(parsed["score_eligible"])
                self.assertEqual(parsed["quota_signal"], "stop")
                self.assertEqual(parsed["quota_admission"]["outcome"], "unknown")
                self.assertIsNone(parsed["usage"]["input_tokens"])
                self.assertIsNone(parsed["usage"]["cost_usd"])
                self.assertEqual(parsed["usage"]["observed_fields"], [])

    def test_bounded_truncated_final_line_preserves_only_diagnostic_usage(self):
        good = line({"type": "assistant", "message": {"id": "m1", "usage": {"input_tokens": 7}}})
        parsed = parse_claude_jsonl([good, '{"type":"assistant"'])
        self.assertEqual(parsed["completion"], "interrupted")
        self.assertFalse(parsed["telemetry_valid"])
        self.assertFalse(parsed["score_eligible"])
        self.assertEqual(parsed["invalid_reason"], "truncated-final-jsonl")
        self.assertEqual(parsed["usage"]["input_tokens"], 7)
        self.assertEqual(parsed["usage"]["status"], "partial")
        self.assertIsNone(parsed["usage"]["cost_usd"])
        self.assertEqual(parse_claude_jsonl([good, '{"type": tru'])["usage"]["input_tokens"], 7)
        with self.assertRaisesRegex(ValueError, "invalid Claude JSONL"):
            parse_claude_jsonl([good, '{"type":"assistant"', good])
        with self.assertRaisesRegex(ValueError, "invalid Claude JSONL"):
            parse_claude_jsonl([good, '{"type": tru}'])
        with self.assertRaisesRegex(ValueError, "invalid Claude JSONL"):
            parse_claude_jsonl([good, '{"type":"assistant"' + " " * 65536])

    def test_nonidentical_terminal_results_fail_closed(self):
        first = {"type": "result", "session_id": "s", "subtype": "success",
                 "usage": {"input_tokens": 10, "output_tokens": 1}, "total_cost_usd": 0.1}
        second = {"type": "result", "session_id": "s", "subtype": "success",
                  "usage": {"input_tokens": 1, "output_tokens": 10}, "total_cost_usd": 0.2}
        with self.assertRaisesRegex(ValueError, "conflicting terminal results"):
            parse_claude_jsonl([line(first), line(second)])
        self.assertEqual(parse_claude_jsonl([line(first), line(first)])["usage"]["input_tokens"], 10)


class CampaignTelemetryTests(unittest.TestCase):
    def test_native_zero_defaults_missing_nonzero_observed_and_cache_alias(self):
        usage = native_usage_summary({"overall_input_tokens": 0, "overall_output_tokens": 7,
            "overall_cache_creation_tokens": 2, "overall_cache_read_tokens": 1,
            "overall_cost_usd": 0.5})
        self.assertIsNone(usage["input_tokens"])
        self.assertEqual(usage["output_tokens"], 7)
        self.assertEqual(usage["cache_creation_tokens"], usage["cache_write_tokens"])
        self.assertIsNone(usage["cost_usd"])
        self.assertEqual(usage["estimated_cost_usd"], 0.5)
        self.assertIsNone(usage["billed_cost_usd"])
        self.assertEqual(usage["cost_semantics"], "estimate-not-billed-actual")

    def test_complete_multiple_cells_and_explicit_zero(self):
        a = parse_claude_jsonl([line({"type": "result", "subtype": "success",
            "total_cost_usd": 0, "usage": {"input_tokens": 0, "output_tokens": 0,
            "reasoning_tokens": 0, "cache_creation_input_tokens": 0,
            "cache_read_input_tokens": 0}})])["usage"]
        b = parse_claude_jsonl([line({"type": "result", "subtype": "success",
            "total_cost_usd": 0.2, "usage": {"input_tokens": 3, "output_tokens": 2,
            "reasoning_tokens": 1, "cache_creation_input_tokens": 1,
            "cache_read_input_tokens": 0}})])["usage"]
        summary = aggregate_usage([cell("a", a), cell("b", b)])
        self.assertEqual(summary["input_tokens"], 3)
        self.assertEqual(summary["reasoning_tokens"], 1)
        self.assertEqual(summary["total_tokens"], 6)
        self.assertEqual(summary["cost_usd"], 0.2)
        self.assertIsNone(summary["billed_cost_usd"])
        self.assertEqual(summary["coverage"]["input_tokens"], {"observed_cells": 2, "attempted_cells": 2})
        partial = aggregate_usage([cell("a", a), cell("b", b), cell("c", None, valid=False, completion="unknown")])
        self.assertIsNone(partial["total_tokens"])
        self.assertIsNone(partial["cost_usd"])
        self.assertIsNone(partial["billed_cost_usd"])
        self.assertEqual(partial["observed_subtotals"]["total_tokens"], 6)
        self.assertEqual(partial["cell_receipts"], 2)

    def test_cost_semantics_do_not_mix_or_default_to_zero(self):
        provider = parse_claude_jsonl([line({"type": "result", "subtype": "success",
            "total_cost_usd": 0.3})])["usage"]
        estimate = native_usage_summary({"overall_cost_usd": 0.4})
        mixed = aggregate_usage([cell("provider", provider), cell("estimate", estimate)])
        self.assertIsNone(mixed["cost_usd"])
        self.assertIsNone(mixed["estimated_cost_usd"])
        self.assertEqual(mixed["cost_semantics"], "mixed-not-additive")
        ambiguous = dict(provider, cost_semantics="n/a")
        with self.assertRaisesRegex(ValueError, "cost without explicit semantics"):
            aggregate_usage([cell("ambiguous", ambiguous)])
        with self.assertRaisesRegex(ValueError, "invalid cell telemetry receipt"):
            aggregate_usage(["not-a-receipt"])
        with self.assertRaisesRegex(ValueError, "billed cost requires independent billing evidence"):
            aggregate_usage([cell("billed", dict(provider, billed_cost_usd=0.3))])

    def test_cell_replay_and_unbound_rows_are_rejected(self):
        usage = native_usage_summary({"overall_output_tokens": 2})
        original = cell("same", usage)
        with self.assertRaisesRegex(ValueError, "duplicate or replayed"):
            aggregate_usage([original, dict(original)])
        with self.assertRaisesRegex(ValueError, "stable cell identity"):
            aggregate_usage([{"usage": usage, "telemetry_valid": True, "completion": "complete"}])

    def test_invalid_cell_keeps_other_subtotals_without_promoting_full_total(self):
        valid = cell("valid", native_usage_summary({"overall_input_tokens": 5}))
        invalid = cell("invalid", native_usage_summary({"overall_input_tokens": 7}),
                       valid=False, completion="interrupted")
        summary = aggregate_usage([valid, invalid])
        self.assertIsNone(summary["input_tokens"])
        self.assertEqual(summary["observed_subtotals"]["input_tokens"], 5)
        self.assertEqual(summary["invalid_cell_ids"], [invalid["cell_id"]])
        interrupted = cell("interrupted", native_usage_summary({"overall_input_tokens": 7}),
                           completion="interrupted")
        partial = aggregate_usage([valid, interrupted])
        self.assertIsNone(partial["input_tokens"])
        self.assertEqual(partial["observed_subtotals"]["input_tokens"], 12)

    def test_worker_receipt_quarantine_is_per_cell_and_v2_compatible(self):
        good_id = hashlib.sha256(b"good").hexdigest()
        bad_id = hashlib.sha256(b"bad").hexdigest()
        good_worker = {"schema": "clawgauge.personal-cell-receipt.v2", "cell_sha256": good_id,
                       "usage": native_usage_summary({"overall_input_tokens": 5})}
        good, rejected = bind_worker_usage(good_id, good_worker, process_exit_code=0, process_timed_out=False)
        self.assertFalse(rejected)
        self.assertEqual(good["completion"], "complete")
        bad_worker = {"schema": "clawgauge.personal-cell-receipt.v2", "cell_sha256": bad_id,
                      "usage": dict(native_usage_summary({"overall_input_tokens": 7}), input_tokens=-7)}
        bad, rejected = bind_worker_usage(bad_id, bad_worker, process_exit_code=0, process_timed_out=False)
        self.assertTrue(rejected)
        self.assertFalse(bad["telemetry_valid"])
        summary = aggregate_usage([good, bad])
        self.assertEqual(summary["observed_subtotals"]["input_tokens"], 5)
        self.assertIsNone(summary["input_tokens"])
        with self.assertRaisesRegex(ValueError, "usage receipt"):
            aggregate_usage([cell("no-usage", None)])

    def test_complete_worker_receipt_needs_observed_clean_exit(self):
        good_id = hashlib.sha256(b"clean-exit").hexdigest()
        failed_id = hashlib.sha256(b"cleanup-failure").hexdigest()
        usage = native_usage_summary({"overall_input_tokens": 5})
        worker_receipt = {"schema": "clawgauge.personal-cell-receipt.v2",
                          "cell_sha256": failed_id, "usage": usage,
                          "telemetry_valid": True, "completion": "complete"}
        for exit_code, timed_out, completion in (
            (70, False, "failed"), (1, False, "failed"), (-9, False, "failed"),
            (None, False, "unknown"), (True, False, "unknown"),
            (0, None, "unknown"), (0, True, "interrupted"),
        ):
            with self.subTest(exit_code=exit_code, timed_out=timed_out):
                failed, rejected = bind_worker_usage(
                    failed_id, worker_receipt,
                    process_exit_code=exit_code, process_timed_out=timed_out,
                )
                self.assertFalse(rejected)  # Receipt is valid; process outcome is not.
                self.assertFalse(failed["telemetry_valid"])
                self.assertFalse(failed["score_eligible"])
                self.assertTrue(failed["diagnostic_only"])
                self.assertEqual(failed["completion"], completion)
                self.assertEqual(failed["usage"]["input_tokens"], 5)
                failed_only = aggregate_usage([failed])
                self.assertIsNone(failed_only["input_tokens"])
                self.assertIsNone(failed_only["observed_subtotals"]["input_tokens"])
                self.assertEqual(failed_only["diagnostic_observed_subtotals"]["input_tokens"], 5)
        clean_worker = dict(worker_receipt, cell_sha256=good_id)
        good, rejected = bind_worker_usage(good_id, clean_worker, process_exit_code=0, process_timed_out=False)
        self.assertFalse(rejected)
        self.assertTrue(good["score_eligible"])
        self.assertEqual(aggregate_usage([good])["input_tokens"], 5)
        failed, _ = bind_worker_usage(failed_id, worker_receipt, process_exit_code=70, process_timed_out=False)
        mixed = aggregate_usage([good, failed])
        self.assertIsNone(mixed["input_tokens"])
        self.assertEqual(mixed["observed_subtotals"]["input_tokens"], 5)
        self.assertEqual(mixed["diagnostic_observed_subtotals"]["input_tokens"], 5)
        self.assertEqual(mixed["coverage"]["input_tokens"]["observed_cells"], 1)
        with self.assertRaisesRegex(ValueError, "failed worker process"):
            aggregate_usage([dict(good, process_exit_code=70)])

    def test_worker_cost_tuple_allowlist_quarantines_tampering_without_reflection(self):
        private = "PRIVATE_PROMPT_TOKEN_ABC123"
        bad_id = hashlib.sha256(b"tampered-cost").hexdigest()
        good_id = hashlib.sha256(b"untampered-cost").hexdigest()
        provider = parse_claude_jsonl([line({"type": "result", "subtype": "success",
            "total_cost_usd": 0, "usage": {"input_tokens": 5}})])["usage"]
        native = native_usage_summary({"overall_input_tokens": 3, "overall_cost_usd": 0.4})
        good_worker = {"schema": "clawgauge.personal-cell-receipt.v2",
                       "cell_sha256": good_id, "usage": native}
        good, rejected = bind_worker_usage(good_id, good_worker, process_exit_code=0, process_timed_out=False)
        self.assertFalse(rejected)
        self.assertEqual(good["usage"]["cost_semantics"], "estimate-not-billed-actual")
        self.assertIsNone(native["cost_usd"])
        self.assertIsNone(native_usage_summary({"overall_cost_usd": 0})["estimated_cost_usd"])
        self.assertEqual(provider["cost_usd"], 0.0)  # Explicit JSONL zero is observed.
        self.assertEqual(provider["cost_semantics"], CLAUDE_COST_SEMANTICS)
        provider_worker = dict(good_worker, usage=provider)
        bound_provider, rejected = bind_worker_usage(
            good_id, provider_worker, process_exit_code=0, process_timed_out=False,
        )
        self.assertFalse(rejected)

        self.assertEqual(aggregate_usage([bound_provider])["cost_usd"], 0.0)
        self.assertEqual(aggregate_usage([good, cell("provider-mixed", provider)])["cost_semantics"],
                         "mixed-not-additive")
        mutations = [
            dict(provider, **{field: private})
            for field in ("cost_semantics", "cost_basis", "cost_provenance")
        ] + [
            dict(provider, cost_semantics={"private": private}),
            dict(provider, cost_basis=None),
            dict(provider, cost_provenance="n/a"),
            dict(provider, cost_usd=0.1),
            dict(provider, provider_reported_cost_usd=None),
            dict(provider, estimated_cost_usd=0.1),
            dict(provider, cost_semantics="n/a", cost_basis="n/a", cost_provenance="n/a"),
            dict(native, cost_usd=0.2),
            dict(native, estimated_cost_usd=0),
            dict(native, estimated_cost_usd=None),
        ]
        for usage in mutations:
            with self.subTest(usage=usage):
                bad_worker = dict(good_worker, cell_sha256=bad_id, usage=usage)
                bad, rejected = bind_worker_usage(
                    bad_id, bad_worker, process_exit_code=0, process_timed_out=False,
                )
                self.assertTrue(rejected)
                self.assertIsNone(bad["usage"])
                summary = aggregate_usage([good, bad])
                self.assertIsNone(summary["input_tokens"])
                self.assertEqual(summary["observed_subtotals"]["input_tokens"], 3)
                self.assertEqual(summary["observed_subtotals"]["estimated_cost_usd"], 0.4)
                self.assertEqual(summary["cost_semantics"], "estimate-not-billed-actual")
                self.assertNotIn(private, json.dumps(summary))
                self.assertNotIn(private, json.dumps(bad))
        with self.assertRaisesRegex(ValueError, "invalid cell cost labels"):
            aggregate_usage([cell("raw-untrusted", dict(provider, cost_provenance=private))])


    def test_worker_usage_shape_is_closed_and_private_extras_do_not_persist(self):
        private = "PRIVATE_PROMPT_TOKEN_SHAPE_BOUNDARY"
        cell_id = hashlib.sha256(b"closed-usage-shape").hexdigest()
        base = native_usage_summary({"overall_input_tokens": 3, "overall_cost_usd": 0.25})

        def worker(usage):
            return {"schema": "clawgauge.personal-cell-receipt.v2",
                    "cell_sha256": cell_id, "usage": usage,
                    "telemetry_valid": True, "completion": "complete"}

        mutations = []
        extra = dict(base, PRIVATE_PROMPT_TOKEN=private)
        mutations.append(extra)
        for field in ("status", "provenance"):
            value = dict(base)
            value[field] = private
            mutations.append(value)
        unknown_observed = dict(base)
        unknown_observed["observed_fields"] = [*base["observed_fields"], private]
        mutations.append(unknown_observed)
        duplicate_observed = dict(base)
        duplicate_observed["observed_fields"] = [*base["observed_fields"], base["observed_fields"][0]]
        mutations.append(duplicate_observed)
        mismatched_observed = dict(base)
        mismatched_observed["observed_fields"] = []
        mutations.append(mismatched_observed)
        missing_field = dict(base)
        missing_field.pop("provenance")
        mutations.append(missing_field)

        for usage in mutations:
            bound, rejected = bind_worker_usage(
                cell_id, worker(usage), process_exit_code=0, process_timed_out=False,
            )
            self.assertTrue(rejected)
            self.assertFalse(bound["telemetry_valid"])
            self.assertFalse(bound["score_eligible"])
            self.assertNotIn(private, json.dumps(bound, sort_keys=True))
            with self.assertRaisesRegex(ValueError, "usage|observed|provenance"):
                aggregate_usage([cell("direct-invalid", usage)])

        clean, rejected = bind_worker_usage(
            cell_id, worker(base), process_exit_code=0, process_timed_out=False,
        )
        self.assertFalse(rejected)
        self.assertTrue(clean["telemetry_valid"])
        self.assertTrue(clean["score_eligible"])


class DirectClaudeBindingTests(unittest.TestCase):
    def setUp(self):
        self.route = "anthropic/claude-opus-5-5"
        self.argv = [DIRECT_ROUTER, "--auth-profile", "personal", "-p", "--model", "claude-opus-5-5"]
        self.env = {"CLAUDE_AUTH_ROUTER_ROTATE_ON_RATE_LIMIT": "0"}
        self.pins = {"expected_cell_id": hashlib.sha256(b"cell").hexdigest(),
                     "expected_launcher_sha256": hashlib.sha256(b"launcher").hexdigest(),
                     "expected_launcher_path": "/synthetic/benchmark-only-launcher",
                     "expected_launcher_version": "0.1.0",
                     "expected_cli_sha256": hashlib.sha256(b"claude-cli").hexdigest(),
                     "expected_cli_version": "2.1.274"}
        self.observed = {
            "requested_route": self.route, "resolved_route": self.route, "response_route": self.route,
            "cell_id": self.pins["expected_cell_id"],
            "auth_profile": "personal", "auth_source": "direct-anthropic-subscription",
            "router_path": DIRECT_ROUTER, "fallback_routes": [], "automatic_retries": 0,
            "router_sha256": DIRECT_ROUTER_SHA256,
            "launcher_path": self.pins["expected_launcher_path"],
            "launcher_sha256": self.pins["expected_launcher_sha256"],
            "launcher_version": self.pins["expected_launcher_version"],
            "claude_cli_sha256": self.pins["expected_cli_sha256"],
            "claude_cli_version": self.pins["expected_cli_version"],
            "api_key_source": "none", "overage_enabled": False, "is_using_overage": False,
            "isolated_home": True, "notification_policy": "disabled", "hook_policy": "disabled",
            "account_rotations": 0, "fallback_attempts": 0, "resume_attempts": 0,
            "notifications_sent": 0, "notification_attempts": 0, "hooks_executed": 0,
            "observation_source": "independent-per-invocation",
        }

    def test_exact_direct_binding(self):
        validate_direct_claude_binding(self.argv, self.env, self.observed, self.route, **self.pins)

    def test_missing_pin_rotation_fallback_retry_and_registry_only_fail(self):
        invalid = [
            (self.argv[0:1] + self.argv[3:], self.env, self.observed, self.route),
            (self.argv, {}, self.observed, self.route),
            (self.argv, self.env, dict(self.observed, fallback_routes=["openrouter/anthropic/claude-opus-5-5"]), self.route),
            (self.argv, self.env, dict(self.observed, automatic_retries=1), self.route),
            (self.argv, self.env, dict(self.observed, observation_source="active-registry-profile"), self.route),
            (self.argv, self.env, {}, self.route),
            (self.argv, self.env, self.observed, "openrouter/anthropic/claude-opus-5-5"),
            (self.argv + ["--fallback", "openrouter/anthropic/claude-opus-5-5"], self.env, self.observed, self.route),
            (self.argv, dict(self.env, OPENROUTER_API_KEY="synthetic"), self.observed, self.route),
            (self.argv, self.env, dict(self.observed, automatic_retries=False), self.route),
            ([DIRECT_ROUTER, "-p", "--auth-profile", "personal", "--model", "claude-opus-5-5"], self.env, self.observed, self.route),
            (["~/.local/bin/claude-auth-router.sh", *self.argv[1:]], self.env, self.observed, self.route),
            (self.argv + ["--auth-profile=other"], self.env, self.observed, self.route),
            (self.argv + ["--profile", "other"], self.env, self.observed, self.route),
            (self.argv + ["--model=claude-sonnet-5"], self.env, self.observed, self.route),
            (self.argv + ["--notify"], self.env, self.observed, self.route),
            (self.argv + ["--resume", "synthetic"], self.env, self.observed, self.route),
            (self.argv, self.env, self.observed, "claude/claude-opus-5-5"),
        ]
        for args in invalid:
            with self.subTest(args=args), self.assertRaises(ValueError):
                validate_direct_claude_binding(*args, **self.pins)

    def test_source_chat_notification_context_must_be_scrubbed(self):
        for name in (
            "OPENCLAW_MCP_CURRENT_CHANNEL_ID", "OPENCLAW_MCP_SOURCE_REPLY_DELIVERY_MODE",
            "OPENCLAW_MCP_SESSION_KEY", "OPENCLAW_MCP_MESSAGE_CHANNEL",
            "OPENCLAW_MCP_CURRENT_THREAD_TS",
        ):
            with self.subTest(name=name), self.assertRaises(ValueError):
                validate_direct_claude_binding(self.argv, dict(self.env, **{name: "synthetic"}), self.observed, self.route, **self.pins)

    def test_all_unallowlisted_argv_env_and_observer_side_effects_fail(self):
        for flag in ("--notify", "--auth-profile=other", "--profile=other", "--retry=1",
                     "--resume=synthetic", "--fallback=other", "--provider=other",
                     "--model=claude-sonnet", "--hooks", "--continue"):
            with self.subTest(flag=flag), self.assertRaises(ValueError):
                validate_direct_claude_binding(self.argv + [flag], self.env, self.observed, self.route, **self.pins)
        for name in ("CLAUDE_AUTH_ROUTER_NOTIFY", "CLAUDE_CODE_USE_BEDROCK",
                     "ANTHROPIC_API_KEY", "OPENROUTER_API_KEY", "OPENCLAW_MCP_ARBITRARY_SOURCE_CHAT",
                     "CLAUDE_HOOKS", "AWS_ACCESS_KEY_ID"):
            with self.subTest(name=name), self.assertRaises(ValueError):
                validate_direct_claude_binding(self.argv, dict(self.env, **{name: "1"}), self.observed, self.route, **self.pins)
        for name, value in (("router_sha256", "0" * 64), ("launcher_sha256", "0" * 64),
                            ("launcher_path", "/wrong/launcher"), ("launcher_version", "0.2.0"),
                            ("claude_cli_version", "2.1.0"), ("api_key_source", "env"),
                            ("overage_enabled", True), ("isolated_home", False),
                            ("notification_policy", "enabled"), ("hook_policy", "enabled"),
                            ("notifications_sent", 1),
                            ("hooks_executed", 1), ("resume_attempts", 1)):
            with self.subTest(name=name), self.assertRaises(ValueError):
                validate_direct_claude_binding(self.argv, self.env,
                                               dict(self.observed, **{name: value}), self.route, **self.pins)


if __name__ == "__main__":
    unittest.main()
