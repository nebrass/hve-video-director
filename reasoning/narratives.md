# Engineering and briefing direction

Match the **intent in the request**, not the input format. "Explain this change to new hires"
and "ask leadership whether to expand it" are different films even with identical inputs.
Record the chosen angle and one takeaway in ordinary `context.md` prose. Combine rows where
useful; no new content mode, storyboard key or creative default. Confirm audience and outcome
when materially unclear. Show the user the evidence gaps before proposing a stronger story.

## Choose the argument

| Intent | Research first | Sequence, pacing and image |
|---|---|---|
| Architecture explainer | Entry point, owners, dependencies, call direction, return and failure paths at one revision | Follow one request. Start with the visible outcome, locate the caller, reveal one dependency at a time, then replay the verified return. Pause on the boundary that explains the design. |
| Technical deep dive | Before/after code, relevant test and actual observations | Reproduce the constraint in words; trace the affected branch; highlight the smallest meaningful change. Hold on the consequence, then compare like-for-like results and limits. |
| Onboarding | Prerequisites, mental model, first safe task, expected check | Orient on a stable map. Zoom into one responsibility, show where to change it, then return to the map with the observable success signal. Define acronyms once. |
| Training | Ordered task, options, wrong turn, recovery and final verification | Show the payoff, then deliberate chapters around real actions. Allow time to follow each control. Reuse scenario requirements for a requested demonstration; do not fake a successful recording. |
| Sprint review | Agreed scope at cutoff, done criteria, deferred work, conflicting states | Lead with what can be shown. Separate completed, deferred and disputed items; linger on one proof, then close with the blocker and next decision. Never count a disputed item as done. |
| Release update | Release tag, comparison base, checks, environment and rollout evidence | State what changed for whom, show a focused diff or a real interaction, then give compatibility and rollout limits. Cut minor fixes before dropping a material caveat. |
| Incident review | Clock/time zone, telemetry windows, mitigations, decision log | Establish impact and recovery, reconstruct on a labeled timeline, then contrast confirmed causes with hypotheses. Slow down for uncertainty and corrective actions. Avoid blame and private identities. |
| Decision proposal | Alternatives, constraints, evidence, risk and reversibility | Lead with the ask. Hold options on the same scale, reveal the trade-off, then specify the reversible step, decision owner by role and success criterion when known. |
| Executive briefing | Decision, measured impact vs target, costs, confidence | Ask first. Show one meaningful comparison, name the trade-off in plain language, end with the requested action and guardrail. Leave time to read the numbers before speaking the implication. |
| Narrated PowerPoint | Ordered visible slides, approved notes, charts and brand permissions | Extract the thesis and evidence, not the layout. Turn a dense slide into question → diagram or comparison → implication → decision. Preserve qualifiers and approved branding. Narrate why the evidence matters rather than reading labels. |

For a mixed audience, lead with the decision and use a single traced request as its proof.
Never borrow a figure from another environment, infer causality from a timeline, or invent
ROI, owners or deadlines. If no interface is in scope use the confirmed no-product route;
only request capture of what the film actually needs.

## Select a treatment

Use the existing `reasoning/scene-analysis.md` questions and budgets, `grammar/metaphors.md`,
camera and motion grammars, and capability derivation. Do not force a runtime from this table.
Consult `REGISTRY_CATALOG` first. The runnable synthetic exemplars under `templates/evidence/`
cover specific gaps: adapt one scene, its scoped styles and the relevant `theme.css` rules to
the approved identity, timing, unique composition ID and canvas. The parent provides the pinned
GSAP dependency. The scratch harness is `test/preview_evidence.py`, not a second renderer.

- **Path (`flow.html`):** draw only verified nodes and directed edges. Keep positions stable;
  stage caller → lookup → cache, then trace the result back. Solid synchronous edges, dashed
  labeled asynchronous work; no implied wait or invented return. Label an illustration as such.
  On narrow canvases stack stations and reserve a separate return lane.
- **Code (`code.html`):** use a short, cleared contiguous excerpt, escaped as literal text.
  Preserve indentation, spelling and order; mark gaps or pseudocode explicitly. Keep context
  still while emphasis moves from the guard to the consequence. For a diff, label removal
  and addition with signs and text as well as color. Never shrink an entire editor to fit.
- **Comparison (`comparison.html`):** use a common zero baseline for lengths, readable ticks,
  period, population and units. Recompute every coordinate and delta. Reveal observations at
  their actual lengths; label targets separately. For a time series space by real timestamps,
  mark gaps and do not smooth or interpolate missing observations.
- **Decision (`decision.html`):** one ask, one visual interval, one trade-off and a guardrail.
  Example: the gap from a measured 84 ms to a target of 60 ms is 24 ms, not a realized benefit.
  Keep the last meaningful state readable through the decision line.

Reuse one typographic hierarchy, baseline grid, margins, light direction and semantic colors.
Use text and geometry in addition to color. Motion should answer what moved, what changed or
what depends on what. Preserve the reader's anchor across cuts; no gratuitous travel or rows
of interchangeable cards. Use Three.js only when spatial understanding warrants it under the
existing ceiling and taxonomy. An authorized pre-rendered Blender shot can be supplied media
when depth matters; neither Blender nor a particular GPU is a prerequisite.
For new Blender footage use the Phase-1 optional decision and `workflows/blender.md`.
Prefer an exploded reveal where a replica is hidden behind another layer; cut to the
existing flat diagram to explain ordinary routing. For Power BI, protect the actual data,
slicers, axes, units and labels: reveal a blank plate first and show cleared UI locally,
front-facing and stationary before an action. Do not animate quantitative comparisons in 3D.

## Visual review

At Phase 3 check the source, line order, arithmetic, planned reading time and approved design.
At Phase 4 use the existing lint, browser, seam and motion checks; include actual start, middle,
end and boundary samples, then inspect each image at intended playback size. At Phase 5 review
again with final sound, subtitle placement and decoded frames. A report with no samples is
not visual verification. Keep findings with the existing checkpoint, repair and resample.

| Mechanical evidence | Human judgment still required |
|---|---|
| Evidence reference, permissions, source digest, signed delta, frame and requirement checks | Does the source actually support the wording, scope, diagram, ordering, target and causal claim? Does any image, caption, audio or metadata disclose private content? |
| Browser layout and contrast findings, motion and seam reports | Check clipping and legibility including small labels, edge direction, highlights, contrast during motion, subtitle clearance, continuity, sufficient holds and no misleading axes. |
| VO budget, section verification, assembled timing and caption checks | Listen for missing negations, mispronunciations and changed units. Watch transitions and spoken references at normal speed; check real cue alignment and localized readability. |
