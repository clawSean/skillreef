---
name: "think-tank"
description: "Convene an isolated advisory panel for decisions, plans, reviews, architecture, UX, research, and strategy; synthesize distinct evidence-backed perspectives."
user-invocable: true
disable-model-invocation: true
---

# Think Tank

Convene Think Tank when the reviewer explicitly requests Think Tank in ordinary language
or invokes `$think-tank`, `/think_tank`, or `/skill think-tank`. If explicit-only
eligibility hides it from `skills_read`, load it with
`skill_workshop(action="view", name="think-tank")`. Think Tank is a real advisory panel,
not one model replaying its own answer through sequential lenses. It advises;
implementation or external action still requires the user's request.

## Product contract

- Present one user-facing action: **Think Tank / Get perspectives**. Do not expose
  Direct, a mode picker, or internal evaluation arms.
- Use the active chat as framer and synthesizer. It owns user intent, the neutral
  packet, panel composition, verification, and final answer.
- Run context-separated panelists even when they use the same model. Record actual
  models/providers and call same-model seats `context-separated`, never
  model-diverse or independent experts.
- Keep Direct only as a hidden control in evaluation campaigns. Never use a
  parent recommendation as a production prepass or send it to panelists.
- Preserve relevant read, search, browser, and research tools. Panelists may
  inspect authorized code, tests, docs, configuration, and primary sources.
  They do not mutate, publish, purchase, message, deploy, or change production
  during an advisory run.

## Run workflow

1. **Freeze a neutral packet.** Infer the question, owner goal, options,
   constraints, non-goals, evidence pointers, unknowns, desired decision,
   success/reversal criteria, data tier, and budget from authorized context. Do
   not include the parent's preferred answer. Ask at most one clarification only
   when the case cannot be grounded.

2. **Compose before results.** Select up to three complementary method charters
   from [the panel architecture](references/aid/docs/PANEL_ARCHITECTURE.md).
   Choose different reasoning jobs, objectives, assumptions, evidence territories,
   and deliverables—not different titles. Omit a seat when no distinct question
   exists. Keep model/provider choice separate from method choice.

3. **Dispatch blind first passes.** Prefer native same-agent Codex children with
   `fork_turns="none"`; otherwise use the runtime's fresh isolated-session
   equivalent such as OpenClaw `context:"isolated"`. Give each seat the neutral
   packet plus only its private charter and no peer output. Run seats in parallel
   when available.

   Fresh transcript is not a clean room: children may inherit workspace
   instructions, tool policy, and bootstrap context. Record the actual mechanism,
   route, inherited context, and effective tools. Do not claim packet-only,
   read-only, or mutation-enforced isolation unless the runtime proves it.
   Keep each seat task-bounded and read-only except for its assigned report.
   Before dispatch, follow [report-or-error delivery](references/report-delivery.md):
   create a run-unique task-local manifest, declare a deadline, and arm and verify
   a scheduler-backed failure notice to the originating conversation. Do not
   start a panel whose fallback cannot be armed; deliver a blocked report instead.
   Assign each seat its own report path and receipt marker. Require the complete
   report to be saved before signaling completion; include it in the final result
   too. Save the neutral packet and required seats before dispatch; record returned
   run handles and supported history locators (or history-unavailable) immediately
   per report-or-error delivery. Never reuse old paths or count stale artifacts.
   The deadline backstop must not depend on a child announcement or another model.
   Keep bounded panels in the active turn: do independent work, then use native
   `wait_agent` when collection is the next blocked step. Do not end the parent
   turn merely because workers are still running. For a genuinely later-turn
   result, use the runtime's supported yield and preserve the manifest path in
   its continuation; distinguish successful file recovery from wake-up delivery.
   At collection or resume, follow the recovery ladder in report-or-error
   delivery: saved report, supported session history, then current-run evidence.
   Read and verify the actual findings before counting a seat as received; a
   completion event alone is not a report. Recover completed work without
   rerunning it, and keep history-only evidence separate from worker report files.

4. **Require decision-relevant output.** Each charter defines its own output
   shape. Each seat identifies material findings, decisive evidence and
   provenance, assumptions, falsifier or strongest counterevidence, and decision
   implication. Do not require identical recommendation templates. Do not invent
   thresholds, percentages, durations, architectures, acceptance suites, or
   specifications absent evidence or the requested deliverable.

5. **Detect fake diversity before peer exposure.** Compare atomic claims and
   evidence paths, not wording. If two seats are substantively duplicative,
   rebrief or replace one once with a genuinely different unanswered question.
   Do not manufacture disagreement. Honest convergence is valid.

6. **Build a minimal claim ledger.** Track action-changing claims, seat, evidence,
   fact/inference/value type, decision impact, conflicts, and verification state.
   Preserve consequential minority findings. Agreement and vote count are not
   evidence.

7. **Challenge selectively.** Run at most one targeted challenge only for a
   consequential conflict that retrievable evidence or a cheap test can resolve.
   Send anonymized conflicting claims and evidence only to the relevant seat(s).
   Skip open debate, consensus pressure, and scheduled cross-examination.

8. **Verify load-bearing claims.** Check current canonical source, primary docs,
   tests, observed artifacts, or a qualified human source. Remove or mark claims
   that contradict verified artifacts. Preserve unresolved factual uncertainty
   and value disagreement.

9. **Synthesize concisely.** Lead with the recommendation. Show only materially
   distinct perspectives, consequential disagreement or convergence, verified
   deciding facts, and the next action/proof or reversal condition needed for the
   decision. Keep internal routing, ledger detail, raw transcripts, and routine
   provenance offstage unless the reviewer asks or a limitation changes the answer.
   Match the requested altitude; a decision does not become a specification.
   Every started run ends with a delivered complete, partial, failed, or cancelled
   report—not silence. All verified saved reports can support a complete panel
   despite missing notifications. Otherwise deliver recovered findings with their
   provenance, uncertainty and missing work; partial logs are not reviewer
   verdicts. Observe the recovery deadline and Stop rules. Save the exact
   final text and real message receipt per report-or-error delivery; a saved
   synthesis or successful worker is not confirmed delivery. Keep the backstop
   armed until the receipt is recorded. Do not silently extend the deadline.

10. **Preserve evidence only through a supported path.** Keep routine runs in the
    conversation. When a run materially changes Think Tank or warrants durable
    evaluation evidence, publish a compact record through Skill Workshop as a
    separate maintenance action. Do not write directly inside the Workshop-owned
    skill or claim a record was saved when it was not. Personal/private records
    use an explicitly authorized owner-local home and are never copied into
    group-visible skill evidence.

## Orchestration

Keep the active chat as orchestrator and final synthesizer for ordinary cases.
Use a hidden stateless manager only when measured or strongly anticipated context
or resume pressure would degrade the parent—for example a multi-case campaign or
several large waves. Call count alone never triggers a manager. The active chat
still owns framing and final synthesis.

Allow one mechanical retry for transport or malformed output. Do not silently
change model, provider, account, billing class, or data exposure. For a low-risk
reversible case, two completed seats may yield an explicitly incomplete panel.
For a consequential case, omit a full-panel verdict when required seats or
verification fail.

## Evaluation boundary

Evaluate prospectively with frozen requests and three hidden arms: solo answer,
compute-matched solo self-review, and panel. Give arms comparable research access
and final-answer limits; blind graders to arm and intermediate transcripts. Count
verified, nonduplicate, decision-relevant improvements and severity-weighted
errors—not verbosity, dissent, confidence, or consensus. Direct is evaluation
only.

The September 29 five-case result evaluated sequential simulated lenses, not this
panel. Preserve it as regression evidence against repetition, specification
inflation, stale-source preference, and arbitrary gates; never cite it as proof
that a real panel failed or succeeded.

## Truthfulness and scope

State material execution limitations that affect the recommendation. Same-model
context separation does not guarantee diversity; behavioral charters and evidence
territories must earn it. No result authorizes downstream implementation,
release, purchase, publication, external send, configuration change, or Gateway
action unless the reviewer separately requests that action.
