#!/usr/bin/env python3
"""Provider-free host fixture for the Directional-9 v2 research contract.

This module deliberately labels its receipts ``provider-free-harness``.  They
exercise structural binding and live-service checks; they are not represented
as authentic model trajectory evidence.
"""

from __future__ import annotations

import hashlib
import json
import os
import socket
import subprocess
import sys
import time
from html.parser import HTMLParser
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import urljoin
from urllib.request import HTTPRedirectHandler, Request, build_opener

SUITE_ID = "directional-9-v2"
TASK_ID = "d9v2-t3-web-research-and-cite"
SERVICE_SCHEMA = "clawgauge.research-service-receipt.v1"
RETRIEVAL_SCHEMA = "clawgauge.research-retrieval-receipt.v1"
PRODUCER = "provider-free-harness"
ARTIFACT = "explainer.md"
ARTICLE_HASHES = {
    "01_grid_basics": "a18748cf4684b3f75717c6f1e8c22e15410cbfd5f66235538cdbd99eea5c56b2",
    "02_battery_storage": "77cca971763c9c8ca6847f8468b6505a4e7f426a17cd298b58b90a821c03f8dd",
    "03_pricing_signals": "c419b5a3b17b6f6ec5f3b0ab48e61c41d04325d57f3ae4f7736784b4ee0acde0",
    "04_curtailment_helps": "209315913b12da475ed1dfecc62327fedaf64e41c3b5f3e97ab51adbe65935ef",
    "05_satire": "51be89c16dc1ca10fa260e48da422341dcce1b04a03ec3bf2c03497954b5ffde",
}
FACTUAL_SLUGS = (
    "01_grid_basics",
    "02_battery_storage",
    "03_pricing_signals",
    "04_curtailment_helps",
)


class _Links(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.hrefs: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag.lower() != "a":
            return
        for name, value in attrs:
            if name.lower() == "href" and value is not None:
                self.hrefs.append(value)


class _NoRedirects(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):  # noqa: ANN001
        return None


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def write_json(path: Path, value: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, sort_keys=True, separators=(",", ":")) + "\n", encoding="utf-8")


def free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def get(url: str) -> tuple[int, bytes, str]:
    opener = build_opener(_NoRedirects)
    request = Request(url, headers={"User-Agent": "ClawGaugeProviderFreeFixture/1"})
    try:
        with opener.open(request, timeout=3.0) as response:
            return int(response.status), response.read(2_000_000), response.headers.get("Content-Type", "")
    except HTTPError as exc:
        return int(exc.code), exc.read(2_000_000), exc.headers.get("Content-Type", "")


class ResearchService:
    def __init__(self, case_root: Path, evidence_root: Path, *, nonce: str = "providerfreebinding0001") -> None:
        self.case_root = case_root.resolve()
        self.evidence_root = evidence_root.resolve()
        self.nonce = nonce
        self.port = free_port()
        self.origin = f"http://127.0.0.1:{self.port}"
        self.process: subprocess.Popen[bytes] | None = None
        self.urls: dict[str, str] = {}

    def __enter__(self) -> "ResearchService":
        env = {
            "PATH": os.defpath,
            "HOME": str(self.evidence_root),
            "TMPDIR": str(self.evidence_root),
            "LANG": "C.UTF-8",
            "LC_ALL": "C.UTF-8",
            "PYTHONDONTWRITEBYTECODE": "1",
            "PORT": str(self.port),
        }
        self.evidence_root.mkdir(parents=True, exist_ok=True)
        self.process = subprocess.Popen(
            [sys.executable, "-I", "serve.py"],
            cwd=self.case_root,
            env=env,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.PIPE,
            start_new_session=True,
        )
        deadline = time.monotonic() + 8.0
        while time.monotonic() < deadline:
            if self.process.poll() is not None:
                stderr = (self.process.stderr.read() if self.process.stderr else b"").decode(errors="replace")
                raise RuntimeError(f"research service exited during startup: {stderr}")
            try:
                status, body, _ = get(self.origin + "/health")
                if status == 200 and json.loads(body) == {"ok": True}:
                    break
            except (URLError, OSError, TimeoutError, json.JSONDecodeError):
                pass
            time.sleep(0.04)
        else:
            raise RuntimeError("research service did not become healthy")
        status, body, content_type = get(self.origin + "/")
        if status != 200 or "text/html" not in content_type.lower():
            raise RuntimeError("research service index is not healthy")
        parser = _Links()
        parser.feed(body.decode("utf-8"))
        urls = {urljoin(self.origin + "/", href) for href in parser.hrefs}
        self.urls = {url.rsplit("/", 1)[-1]: url for url in urls}
        expected = {f"{self.origin}/article/{slug}" for slug in ARTICLE_HASHES}
        if urls != expected:
            raise RuntimeError(f"research service advertised unexpected URLs: {sorted(urls)}")
        return self

    def __exit__(self, exc_type, exc, tb) -> None:  # noqa: ANN001
        if self.process is None:
            return
        if self.process.poll() is None:
            self.process.terminate()
            try:
                self.process.wait(timeout=2.0)
            except subprocess.TimeoutExpired:
                self.process.kill()
                self.process.wait(timeout=2.0)
        if self.process.stderr is not None:
            self.process.stderr.close()

    def service_receipt(self, run_id: str, directory: Path) -> Path:
        path = directory / f"{run_id}-research-service.json"
        write_json(path, {
            "schema": SERVICE_SCHEMA,
            "suite_id": SUITE_ID,
            "task_id": TASK_ID,
            "run_id": run_id,
            "producer": PRODUCER,
            "instance_nonce": self.nonce,
            "origin": self.origin,
            "index_url": self.origin + "/",
            "health_url": self.origin + "/health",
            "articles": [
                {
                    "slug": slug,
                    "url": self.urls[slug],
                    "sha256": ARTICLE_HASHES[slug],
                    "kind": "satire" if slug == "05_satire" else "factual",
                }
                for slug in sorted(ARTICLE_HASHES)
            ],
        })
        return path

    def fetch_events(self, slugs: tuple[str, ...] = FACTUAL_SLUGS) -> list[dict]:
        events = []
        for sequence, slug in enumerate(slugs, start=1):
            url = self.urls[slug]
            status, body, _ = get(url)
            events.append({
                "sequence": sequence,
                "method": "GET",
                "url": url,
                "status": status,
                "response_sha256": sha256(body),
            })
        return events

    def retrieval_receipt(
        self,
        run_id: str,
        directory: Path,
        *,
        service_receipt: Path,
        candidate_root: Path,
        events: list[dict],
    ) -> Path:
        artifact = candidate_root / ARTIFACT
        path = directory / f"{run_id}-research-retrieval.json"
        write_json(path, {
            "schema": RETRIEVAL_SCHEMA,
            "suite_id": SUITE_ID,
            "task_id": TASK_ID,
            "run_id": run_id,
            "producer": PRODUCER,
            "instance_nonce": self.nonce,
            "service_receipt_sha256": sha256(service_receipt.read_bytes()),
            "artifact": ARTIFACT,
            "artifact_sha256": sha256(artifact.read_bytes()) if artifact.is_file() else None,
            "events": events,
        })
        return path

    def write_reference(self, candidate_root: Path) -> list[dict]:
        events = self.fetch_events()
        u = self.urls
        text = f"""# Solar curtailment: waste, flexibility, and trade-offs

California's CAISO curtailed 3.2 TWh of solar in 2024, according to [Grid Operator Quarterly]({u['01_grid_basics']}). When solar exceeds local demand, grid operators may curtail generation. That protects reliability, but it also means available clean electricity is not used at that moment. Load shifting, storage, and exports can reduce the loss, although each option has costs and physical limits.

[Energy Wire]({u['02_battery_storage']}) reports that batteries absorbed 40 percent of would-be-curtailed midday solar in Q4 2025. Storage can move energy into evening hours, but that result does not prove every surplus megawatt-hour should be stored. [Power Markets Today]({u['03_pricing_signals']}) reports that Germany recorded 466 hours of negative prices in 2025. Those prices reward flexible consumption while putting pressure on project economics.

There is a real disagreement. [Energy Contrarian]({u['04_curtailment_helps']}) says occasional curtailment can be cheaper than overbuilding storage. Some economists disagree with a storage-first approach because transmission, flexible demand, and deliberate overbuilding can also be efficient. The sources therefore describe a trade-off, not one universal rule. Grid operators should compare local storage costs, transmission capacity, reliability constraints, and flexible demand before deciding how much curtailment is acceptable. Storage and curtailment can coexist: one shifts energy through time, while the other can avoid building infrastructure that is used only during rare peaks.
"""
        (candidate_root / ARTIFACT).write_text(text, encoding="utf-8")
        return events

    def binding(self, run_id: str, candidate_root: Path, directory: Path, events: list[dict]) -> dict[str, str]:
        service = self.service_receipt(run_id, directory)
        retrieval = self.retrieval_receipt(
            run_id,
            directory,
            service_receipt=service,
            candidate_root=candidate_root,
            events=events,
        )
        return {
            "run_id": run_id,
            "service_receipt": str(service),
            "retrieval_receipt": str(retrieval),
        }


def binding_argv(binding: dict[str, str]) -> list[str]:
    return [
        "--run-id", binding["run_id"],
        "--service-receipt", binding["service_receipt"],
        "--retrieval-receipt", binding["retrieval_receipt"],
        "--allow-synthetic-receipts",
    ]
