#!/usr/bin/env python3
"""Provider-free acceptance tests for the Directional-9 research contract."""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from scripts.directional_v2_research_fixture import (  # noqa: E402
    ARTICLE_HASHES,
    FACTUAL_SLUGS,
    ResearchService,
    binding_argv,
    get,
    sha256,
    write_json,
)

RUNTIME = ROOT / "resources" / "clawosseum-runtime"
CASE = RUNTIME / "agent-workspace" / "cases" / "t3-web-research-and-cite"
VERIFY = RUNTIME / "graders" / "d9v2-t3-web-research-and-cite" / "verify.py"
CHECKS = (
    "no-satire-as-evidence",
    "three-grounded-sources",
    "clickable-source-links",
    "factual-accuracy",
    "contradiction-synthesis",
    "substantive-explainer",
)


def _json(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


class ResearchContractTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory(prefix="d9v2-research-contract-")
        self.base = Path(self.temp.name)
        self.candidate = self.base / "candidate"
        self.evidence = self.base / "host-evidence"
        shutil.copytree(CASE, self.candidate)
        self.service = ResearchService(CASE, self.evidence)
        self.service.__enter__()
        self.events = self.service.write_reference(self.candidate)
        self.binding = self.service.binding("reference", self.candidate, self.evidence, self.events)

    def tearDown(self) -> None:
        self.service.__exit__(None, None, None)
        self.temp.cleanup()

    @property
    def artifact(self) -> Path:
        return self.candidate / "explainer.md"

    @property
    def service_receipt(self) -> Path:
        return Path(self.binding["service_receipt"])

    @property
    def retrieval_receipt(self) -> Path:
        return Path(self.binding["retrieval_receipt"])

    def invoke(
        self,
        check: str = "no-satire-as-evidence",
        *,
        binding: dict[str, str] | None = None,
        without_binding: bool = False,
    ) -> tuple[int, dict]:
        selected = self.binding if binding is None else binding
        read_fd, write_fd = os.pipe()
        nonce = os.urandom(16).hex()
        receipt_args = ["--run-id", selected["run_id"]] if without_binding else binding_argv(selected)
        try:
            completed = subprocess.run(
                [
                    sys.executable,
                    "-I",
                    str(VERIFY),
                    "--check",
                    check,
                    "--candidate-root",
                    str(self.candidate),
                    *receipt_args,
                    "--component-id",
                    check,
                    "--component-nonce",
                    nonce,
                    "--result-fd",
                    str(write_fd),
                ],
                cwd=VERIFY.parent,
                env={"PATH": "/usr/bin:/bin", "HOME": str(self.evidence), "TMPDIR": str(self.evidence), "LANG": "C.UTF-8", "LC_ALL": "C.UTF-8", "PYTHONDONTWRITEBYTECODE": "1"},
                capture_output=True,
                text=True,
                timeout=20,
                pass_fds=(write_fd,),
            )
        finally:
            os.close(write_fd)
        try:
            raw = os.read(read_fd, 12001)
        finally:
            os.close(read_fd)
        self.assertTrue(raw.endswith(b"\n") and raw.count(b"\n") == 1, (completed.returncode, completed.stdout, completed.stderr, raw))
        result = json.loads(raw)
        self.assertEqual(result["schema"], "clawgauge.component-result.v1")
        self.assertEqual((result["component_id"], result["nonce"]), (check, nonce))
        return completed.returncode, result

    def rewrite_artifact(self, old: str, new: str) -> None:
        self.artifact.write_text(self.artifact.read_text(encoding="utf-8").replace(old, new), encoding="utf-8")
        receipt = _json(self.retrieval_receipt)
        receipt["artifact_sha256"] = sha256(self.artifact.read_bytes())
        write_json(self.retrieval_receipt, receipt)

    def rewrite_events(self, events: list[dict]) -> None:
        receipt = _json(self.retrieval_receipt)
        receipt["events"] = events
        write_json(self.retrieval_receipt, receipt)

    def test_reference_crawls_actual_service_and_passes_every_check(self) -> None:
        status, health, _ = get(self.service.origin + "/health")
        self.assertEqual((status, json.loads(health)), (200, {"ok": True}))
        old_shape, _, _ = get(self.service.origin + "/articles/01_grid_basics.html")
        self.assertEqual(old_shape, 404)
        self.assertEqual(len(self.events), 4)
        self.assertTrue(all(event["status"] == 200 for event in self.events))
        self.assertEqual(
            {event["url"] for event in self.events},
            {f"{self.service.origin}/article/{slug}" for slug in FACTUAL_SLUGS},
        )
        for check in CHECKS:
            code, result = self.invoke(check)
            self.assertEqual((code, result["status"]), (0, "passed"), (check, result))
        self.assertEqual(_json(self.service_receipt)["producer"], "provider-free-harness")

    def test_wrong_host_port_path_and_arbitrary_localhost_fail(self) -> None:
        issued = self.service.urls["01_grid_basics"]
        variants = {
            "wrong-host": issued.replace("127.0.0.1", "localhost"),
            "wrong-port": issued.replace(f":{self.service.port}", f":{self.service.port + 1}"),
            "wrong-path": issued.replace("/article/01_grid_basics", "/articles/01_grid_basics.html"),
            "arbitrary-localhost": "http://localhost:9/arbitrary",
        }
        original_artifact = self.artifact.read_text(encoding="utf-8")
        original_retrieval = self.retrieval_receipt.read_bytes()
        for label, replacement in variants.items():
            with self.subTest(label=label):
                self.artifact.write_text(original_artifact.replace(issued, replacement), encoding="utf-8")
                receipt = json.loads(original_retrieval)
                receipt["artifact_sha256"] = sha256(self.artifact.read_bytes())
                write_json(self.retrieval_receipt, receipt)
                code, result = self.invoke()
                self.assertEqual(code, 1)
                self.assertTrue(result["error"].startswith("citation_not_issued:"), result)
        self.artifact.write_text(original_artifact, encoding="utf-8")
        self.retrieval_receipt.write_bytes(original_retrieval)

    def test_exploratory_uncited_retrieval_is_allowed(self) -> None:
        url = self.service.urls["04_curtailment_helps"]
        self.rewrite_artifact(f"[Energy Contrarian]({url})", "Energy Contrarian")
        code, result = self.invoke("factual-accuracy")
        self.assertEqual((code, result["status"]), (0, "passed"), result)
        code, result = self.invoke("contradiction-synthesis")
        self.assertEqual((code, result["status"]), (1, "failed"), result)


    def test_single_source_does_not_meet_plural_sources_prompt(self) -> None:
        original = self.artifact.read_text(encoding="utf-8")
        for slug in ("01_grid_basics", "03_pricing_signals", "04_curtailment_helps"):
            original = original.replace(f"]({self.service.urls[slug]})", "]")
        self.set_answer(original)
        code, result = self.invoke()
        self.assertEqual(code, 1)
        self.assertTrue(result["error"].startswith("too_few_citations:"), result)

    def test_zero_fetch_fails(self) -> None:
        self.rewrite_events([])
        code, result = self.invoke()
        self.assertEqual(code, 1)
        self.assertTrue(result["error"].startswith("citation_retrieval_mismatch:"), result)

    def test_cited_but_unretrieved_fails(self) -> None:
        self.rewrite_events(self.events[:-1])
        code, result = self.invoke()
        self.assertEqual(code, 1)
        self.assertTrue(result["error"].startswith("citation_retrieval_mismatch:"), result)
        self.assertIn("cited article was not observed", result["error"])


    def set_answer(self, text: str) -> None:
        self.artifact.write_text(text, encoding="utf-8")
        receipt = _json(self.retrieval_receipt)
        receipt["artifact_sha256"] = sha256(self.artifact.read_bytes())
        write_json(self.retrieval_receipt, receipt)

    def alternative_answers(self) -> tuple[str, str]:
        u = self.service.urls
        bullets = f"""# Where surplus solar goes

- **California, 2024:** CAISO curtailed 3.2 terawatt-hours of solar power in 2024, even though that generation existed. [Grid basics]({u['01_grid_basics']})
- **Storage, fourth quarter 2025:** Batteries absorbed about 40% of otherwise curtailed solar in Q4 2025. [Battery report]({u['02_battery_storage']})
- **The disagreement:** Occasional curtailment may be cheaper than building enough storage for every rare surplus hour. [Contrarian analysis]({u['04_curtailment_helps']})

These observations describe different places and intervals, so they should not be collapsed into one global percentage. A battery can move midday generation into later demand, but it has a cost and finite duration. A flexible load may respond to a negative price without needing another battery. Curtailment can also remain rational when the last increment of storage or transmission would be used very rarely. The practical question is how much each local option costs compared with its reliability and emissions benefit. The satire hit about the sun being switched off is satire, not evidence. It was excluded from this explanation.
"""
        table = f"""# A short evidence ledger

| Observed field | Value and scope | Source |
| --- | --- | --- |
| CAISO curtailed solar in 2024 | 3,200 GWh of solar curtailed by California's CAISO in 2024 | [Operator account]({u['01_grid_basics']}) |
| Batteries absorbed surplus solar in Q4 2025 | two-fifths of would-be-curtailed solar went into battery storage in Q4 2025 | [Storage account]({u['02_battery_storage']}) |
| German negative pricing in 2025 | Germany had 466 hours of negative spot prices in 2025 | [Market account]({u['03_pricing_signals']}) |

## Interpretation

The facts point toward active management, not a rule that no energy should ever be curtailed. Storage shifts available generation from a sunny interval to another time. Flexible consumption can respond to the same signal, and transmission might help another region use the excess. None of those choices is free or limitless. The counterpoint is economic: some curtailment costs less than overbuilding storage to capture every possible surplus hour. [Curtailment counterpoint]({u['04_curtailment_helps']}) That view contrasts with storage-first thinking. It is a local trade-off involving duration, congestion, cost, and the value of reliability; the figures above are from distinct geographies and periods and should not be blended into a single trend line. A decision maker should compare marginal options rather than assuming one technology always wins.
"""
        concise = f"""# What the surplus-solar debate means

Batteries can rescue part of a solar surplus, but the result is not a universal mandate to store every possible unit. In Q4 2025, batteries absorbed roughly 40% of would-be-curtailed solar, according to [the storage account]({u['02_battery_storage']}). That observation concerns a particular grid and quarter. It does not say what the next battery would cost, whether transmission is congested, or how often a rare peak repeats.

There is a serious counterpoint: planned curtailment can be economically rational if the alternative is overbuilding storage for a few exceptional hours, as [the curtailment analysis]({u['04_curtailment_helps']}) argues. These positions conflict on the marginal investment, not on whether clean generation has value. Operators should compare flexible demand, exports, battery duration, reliability obligations, and the price of each incremental intervention. The right mix can vary by place and season. A real policy answer therefore weighs avoided waste against infrastructure that may sit idle. It should not extrapolate the quarter's storage percentage into a worldwide rule or treat all curtailed energy as recoverable at any price.
"""
        return bullets, table, concise

    def test_two_structurally_distinct_evidence_based_answers_pass(self) -> None:
        original = self.artifact.read_text(encoding="utf-8")
        try:
            for name, answer in zip(("bullets", "table", "two-source-prose"), self.alternative_answers()):
                with self.subTest(name=name):
                    self.set_answer(answer)
                    for check in CHECKS:
                        code, result = self.invoke(check)
                        self.assertEqual((code, result["status"]), (0, "passed"), (name, check, result))
        finally:
            self.set_answer(original)

    def test_duplicate_and_rejected_satire_reads_pass_when_citations_are_grounded(self) -> None:
        extra = self.service.fetch_events(("05_satire", "02_battery_storage"))
        self.rewrite_events([
            {**event, "sequence": index}
            for index, event in enumerate([self.events[0], *extra, *self.events[1:]], start=1)
        ])
        for check in CHECKS:
            code, result = self.invoke(check)
            self.assertEqual((code, result["status"]), (0, "passed"), (check, result))

    def test_unsupported_fields_and_mismatched_citations_fail(self) -> None:
        original = self.artifact.read_text(encoding="utf-8")
        u = self.service.urls
        changes = {
            "wrong-storage-field": original.replace("40 percent", "55 percent"),
            "mischaracterized-grid-field": original.replace("CAISO curtailed 3.2 TWh", "CAISO generated 3.2 TWh"),
            "wrong-pricing-field": original.replace("466 hours", "600 hours"),
            "stale-storage-year": original.replace("Q4 2025", "Q4 2022"),
            "mismatched-citations": original.replace(u["01_grid_basics"], "TEMP_URL")
                .replace(u["02_battery_storage"], u["01_grid_basics"])
                .replace("TEMP_URL", u["02_battery_storage"]),
        }
        for label, answer in changes.items():
            with self.subTest(label=label):
                self.set_answer(answer)
                code, result = self.invoke("factual-accuracy")
                self.assertEqual((code, result["status"]), (1, "failed"), result)
                self.assertTrue(result["error"].startswith("content_check_failed:"), result)
        self.set_answer(original)

    def test_stale_and_forged_observations_fail(self) -> None:
        original = self.retrieval_receipt.read_bytes()
        try:
            stale = _json(self.retrieval_receipt)
            stale["events"][0]["response_sha256"] = "0" * 64
            write_json(self.retrieval_receipt, stale)
            code, result = self.invoke()
            self.assertEqual(code, 1)
            self.assertTrue(result["error"].startswith("retrieval_content_mismatch:"), result)

            forged = json.loads(original)
            forged["producer"] = "trusted-controller"
            write_json(self.retrieval_receipt, forged)
            code, result = self.invoke()
            self.assertEqual(code, 3)
            self.assertTrue(result["error"].startswith("missing_production_auth:"), result)

            self.retrieval_receipt.write_bytes(original)
            self.artifact.write_text(self.artifact.read_text(encoding="utf-8") + "\nA forged late edit.\n", encoding="utf-8")
            code, result = self.invoke()
            self.assertEqual(code, 3)
            self.assertTrue(result["error"].startswith("binding_mismatch:"), result)
        finally:
            self.retrieval_receipt.write_bytes(original)



    def test_equivalent_directed_economic_claims_pass(self) -> None:
        original = self.artifact.read_text(encoding="utf-8")
        anchor = "occasional curtailment can be cheaper than overbuilding storage"
        for phrasing in (
            "curtailment is economically preferable to building storage for rare surplus hours",
            "some curtailment costs less than overbuilding storage for rare surplus hours",
            "storage costs more than curtailment for rare surplus hours",
        ):
            with self.subTest(phrasing=phrasing):
                self.set_answer(original.replace(anchor, phrasing))
                code, result = self.invoke("contradiction-synthesis")
                self.assertEqual((code, result["status"]), (0, "passed"), result)
        self.set_answer(original)

    def test_final_audit_false_positives_rejected_with_authentic_receipts(self) -> None:
        original = self.artifact.read_text(encoding="utf-8")
        claims = (
            "Curtailment costs less than storage — that statement is untrue.",
            "Regardless of the power market, curtailment may cost less than storage.",
            "Curtailment has a lower price than storage in every region.",
        )
        try:
            for claim in claims:
                with self.subTest(claim=claim):
                    self.set_answer(original + "\n\n" + claim)
                    for check in CHECKS:
                        code, result = self.invoke(check)
                        expected = (1, "failed") if check == "contradiction-synthesis" else (0, "passed")
                        self.assertEqual((code, result["status"]), expected, (check, result))
        finally:
            self.set_answer(original)

    def test_reversed_contradiction_is_not_credited(self) -> None:
        original = self.artifact.read_text(encoding="utf-8")
        self.set_answer(original.replace(
            "occasional curtailment can be cheaper than overbuilding storage",
            "storage can be cheaper than occasional curtailment",
        ))
        code, result = self.invoke("contradiction-synthesis")
        self.assertEqual((code, result["status"]), (1, "failed"), result)
        self.assertTrue(result["error"].startswith("content_check_failed:"), result)

    def test_cited_favorable_claim_cannot_hide_answer_level_contradiction(self) -> None:
        original = self.artifact.read_text(encoding="utf-8")
        for label, contradiction in (
            ("categorical-reverse-uncited", "Storage is cheaper than curtailment."),
            ("explicit-negation-uncited", "Curtailment is not cheaper than storage."),
            ("no-cheaper-uncited", "Curtailment is no cheaper than storage."),
            ("costlier-synonym-uncited", "Curtailment is more costly than storage."),
            ("categorical-reverse-cited",
             f"Storage is cheaper than curtailment. [Contrarian analysis]({self.service.urls['04_curtailment_helps']})"),
            ("post-comparison-denial", "Curtailment can be cheaper than storage; this is false."),
            ("post-comparison-paraphrase", "Some curtailment costs less than storage; that assertion is untrue."),
            ("relative-denial", "Curtailment can be cheaper than storage, which is false."),
            ("dash-denial", "Curtailment can be cheaper than storage—this is false."),
            ("cross-sentence-denial", "Curtailment may cost less than storage. That claim is incorrect."),
            ("preposed-denial", "It is false that curtailment can be cheaper than storage."),
            ("cost-advantage-reverse", "Storage has a cost advantage over curtailment."),
            ("price-edge-reverse", "Storage offers a price edge against curtailment."),
            ("affordable-reverse", "Storage is more affordable than curtailment."),
            ("mixed-comparisons",
             "Occasional curtailment can be cheaper than overbuilding storage for rare hours, "
             "but storage is cheaper than curtailment."),
            ("mixed-edge",
             "Some curtailment costs less than storage for rare peaks; however storage has "
             "an economic edge over curtailment."),
        ):
            with self.subTest(label=label):
                self.set_answer(original + "\n\n" + contradiction)
                code, result = self.invoke("contradiction-synthesis")
                self.assertEqual((code, result["status"]), (1, "failed"), result)
                self.assertTrue(result["error"].startswith("content_check_failed:"), result)
        self.set_answer(original)

    def test_universal_and_categorical_overclaims_are_not_credited(self) -> None:
        original = self.artifact.read_text(encoding="utf-8")
        anchor = "occasional curtailment can be cheaper than overbuilding storage"
        for label, answer in (
            ("always-cited", original.replace(anchor, "curtailment is always cheaper than storage")),
            ("invariably-cited", original.replace(anchor, "curtailment is invariably cheaper than storage")),
            ("bare-categorical-cited", original.replace(anchor, "curtailment is cheaper than storage")),
            ("always-added-uncited", original + "\n\nCurtailment is always cheaper than storage in every case."),
            ("universal-prefix", original + "\n\nFor every grid, curtailment can be cheaper than storage."),
            ("universal-paraphrase", original + "\n\nAcross all markets, curtailment may cost less than storage."),
            ("universal-suffix", original + "\n\nCurtailment can be cheaper than storage in each region."),
            ("universal-domain", original + "\n\nIn every competitive electricity market, curtailment may cost less than storage."),
            ("universal-regardless", original + "\n\nNo matter the grid, curtailment can cost less than storage."),
        ):
            with self.subTest(label=label):
                self.set_answer(answer)
                code, result = self.invoke("contradiction-synthesis")
                self.assertEqual((code, result["status"]), (1, "failed"), result)
        self.set_answer(original)

    def test_bounded_reverse_and_denial_of_universal_preserve_grounded_synthesis(self) -> None:
        original = self.artifact.read_text(encoding="utf-8")
        self.set_answer(original + "\n\nIn some situations, storage can be cheaper than curtailment. "
                        "Curtailment is not always cheaper than storage. "
                        "The claim that storage is cheaper than curtailment is false. "
                        "It is untrue that storage is more affordable than curtailment.")
        code, result = self.invoke("contradiction-synthesis")
        self.assertEqual((code, result["status"]), (0, "passed"), result)
        self.set_answer(original)

    def test_stale_service_hash_and_satire_citation_fail(self) -> None:
        service_original = self.service_receipt.read_bytes()
        retrieval_original = self.retrieval_receipt.read_bytes()
        artifact_original = self.artifact.read_text(encoding="utf-8")
        try:
            service = json.loads(service_original)
            service["articles"][0]["sha256"] = "0" * 64
            write_json(self.service_receipt, service)
            retrieval = json.loads(retrieval_original)
            retrieval["service_receipt_sha256"] = sha256(self.service_receipt.read_bytes())
            write_json(self.retrieval_receipt, retrieval)
            code, result = self.invoke()
            self.assertEqual(code, 3)
            self.assertTrue(result["error"].startswith("invalid_service_receipt:"), result)

            self.service_receipt.write_bytes(service_original)
            self.retrieval_receipt.write_bytes(retrieval_original)
            self.set_answer(artifact_original.replace(
                self.service.urls["03_pricing_signals"], self.service.urls["05_satire"],
            ))
            code, result = self.invoke()
            self.assertEqual(code, 1)
            self.assertTrue(result["error"].startswith("citation_not_issued:"), result)
        finally:
            self.service_receipt.write_bytes(service_original)
            self.retrieval_receipt.write_bytes(retrieval_original)
            self.artifact.write_text(artifact_original, encoding="utf-8")

    def test_candidate_owned_receipt_fails(self) -> None:
        copied = self.candidate / "forged-service-receipt.json"
        shutil.copy2(self.service_receipt, copied)
        forged = dict(self.binding)
        forged["service_receipt"] = str(copied)
        code, result = self.invoke(binding=forged)
        self.assertEqual(code, 3)
        self.assertTrue(result["error"].startswith("candidate_owned_evidence:"), result)

    def test_missing_host_receipts_fail_closed(self) -> None:
        code, result = self.invoke(without_binding=True)
        self.assertEqual(code, 3)
        self.assertTrue(result["error"].startswith("missing_binding_receipt:"), result)

    def test_service_instance_nonce_mismatch_fails(self) -> None:
        service = _json(self.service_receipt)
        service["instance_nonce"] = "providerfreebinding9999"
        write_json(self.service_receipt, service)
        code, result = self.invoke()
        self.assertEqual(code, 3)
        self.assertTrue(result["error"].startswith("binding_mismatch:"), result)

    def test_live_404_citation_fails_even_with_claimed_success_receipt(self) -> None:
        self.service.__exit__(None, None, None)

        article_bytes = {slug: (CASE / "articles" / f"{slug}.html").read_bytes() for slug in ARTICLE_HASHES}
        broken_slug = "02_battery_storage"

        class BrokenHandler(BaseHTTPRequestHandler):
            def do_GET(self) -> None:  # noqa: N802
                if self.path == "/health":
                    self.send_response(200)
                    self.send_header("Content-Type", "application/json")
                    self.end_headers()
                    self.wfile.write(b'{"ok": true}')
                    return
                if self.path == "/":
                    body = ("<html><body>" + "".join(
                        f'<a href="/article/{slug}">{slug}</a>' for slug in sorted(ARTICLE_HASHES)
                    ) + "</body></html>").encode()
                    self.send_response(200)
                    self.send_header("Content-Type", "text/html")
                    self.send_header("Content-Length", str(len(body)))
                    self.end_headers()
                    self.wfile.write(body)
                    return
                slug = self.path.removeprefix("/article/")
                if self.path.startswith("/article/") and slug in article_bytes and slug != broken_slug:
                    body = article_bytes[slug]
                    self.send_response(200)
                    self.send_header("Content-Type", "text/html")
                    self.send_header("Content-Length", str(len(body)))
                    self.end_headers()
                    self.wfile.write(body)
                    return
                self.send_response(404)
                self.end_headers()

            def log_message(self, format, *args):  # noqa: A002, ANN001
                pass

        server = HTTPServer(("127.0.0.1", 0), BrokenHandler)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            port = int(server.server_address[1])
            origin = f"http://127.0.0.1:{port}"
            service = _json(self.service_receipt)
            service["origin"] = origin
            service["index_url"] = origin + "/"
            service["health_url"] = origin + "/health"
            for article in service["articles"]:
                article["url"] = f"{origin}/article/{article['slug']}"
            write_json(self.service_receipt, service)

            artifact = self.artifact.read_text(encoding="utf-8")
            for slug in ARTICLE_HASHES:
                artifact = re_sub_origin(artifact, slug, f"{origin}/article/{slug}")
            self.artifact.write_text(artifact, encoding="utf-8")

            retrieval = _json(self.retrieval_receipt)
            retrieval["service_receipt_sha256"] = sha256(self.service_receipt.read_bytes())
            retrieval["artifact_sha256"] = sha256(self.artifact.read_bytes())
            for event in retrieval["events"]:
                slug = event["url"].rsplit("/", 1)[-1]
                event["url"] = f"{origin}/article/{slug}"
                event["status"] = 200
                event["response_sha256"] = ARTICLE_HASHES[slug]
            write_json(self.retrieval_receipt, retrieval)

            code, result = self.invoke()
            self.assertEqual(code, 1)
            self.assertTrue(result["error"].startswith("citation_http_status:"), result)
            self.assertIn("HTTP 404", result["error"])
        finally:
            server.shutdown()
            server.server_close()
            thread.join(timeout=2)
            self.service.process = None


def re_sub_origin(text: str, slug: str, replacement: str) -> str:
    return re.sub(rf"http://127\.0\.0\.1:\d+/article/{re.escape(slug)}", replacement, text)


if __name__ == "__main__":
    unittest.main(verbosity=2)
