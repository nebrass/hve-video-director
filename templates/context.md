# Product Context — {product-name}

## Requested Video

- **Request source:** `project-plan.md` → Video Request (or unavailable for a legacy project)
- **Subject:** {the specific feature/product the user named}
- **Goal:** {what the video should demonstrate or communicate}
- **Requested form:** {demo, promo, walkthrough, or other user wording; not a new content mode}
- **Scenario:** {the requested scenario, a labeled proposal, or not specified}
- **Required detail:** {the user's coverage/depth requirement}
- **Expected result:** {what viewers must see or understand by the end}
- **Constraints:** {explicit inclusions/exclusions; label proposals and unknowns}

Distinguish user-stated requirements, proposals grounded in evidence, and information not
specified. Do not repeat or rewrite the original prompt here. This interpretation is not a
Creative Brief confirmation.

For a researched film, append `[C1]` etc. to each supported finding here, including the
source-evidence cells below when relevant. Summarize qualifications, missing evidence and
audience restrictions. Keep excerpts in `.hve/research.json`. For a document-only subject
omit inapplicable product fields and use findings, decision and requested action instead.

## Product
- **Name:** {name}
- **URL:** {url}
- **One-liner:** {description}
- **Tech stack:** {stack}

## Audience
- **Who:** {target audience}
- **Pain points:** {list}
- **Desired action:** {CTA}
- **Emotional journey:** {what the viewer should feel, in order — e.g. curiosity → tension → relief → confidence}

## Brand
- **Colors:** {palette}
- **Typography:** {fonts}
- **Tone:** {voice}
- **Visual style:** {style}

## Video Concept
- **Type:** {confirmed promo | showcase | tutorial from the Creative Brief}
- **Angle:** {chosen concept}
- **Duration request:** {user-stated value or not specified; confirm in Phase 1}
- **Theme request:** {user-stated value or not specified; confirm in Phase 1}
- **Voice request:** {user-stated value or not specified; confirm in Phase 1}

## Features to Highlight
1. {requested feature or an aspect of it} — {why it matters to the stated goal}
2. ...

## Demonstration Scenario

Include this section only for a requested scenario/walkthrough; omit it otherwise.

- **Situation:** {typical use case grounded in the chosen source}
- **Starting state and data:** {actual prerequisites or explicitly unresolved inputs}
- **Expected final result:** {observable result, not invented metrics}

| ID | Step / option / outcome | Source evidence | Action / demonstrated value | Depends on | Observable result |
|---|---|---|---|---|---|
| R1 | {required step or control} | {source-relative code/docs reference or user explanation} | {what to do/show} | {prior IDs or none} | {visible state} |
| R2 | Final result | {evidence for the expected behavior} | {inspect the result} | {prior IDs} | {visible result} |

Add a row for every required step, granular control/option, and outcome; the final result has its
own row. Keep IDs stable after approval. Explicit scope changes require the user's decision,
recorded in the project plan's Decision Log; an unresolved item is never completed coverage.
Approval is the existing Phase-0 checkpoint, not the presence of this table.

This is the canonical requirement inventory, not the frame/capture map. Phase 1 maps these IDs
in the storyboard's Scenario Coverage section and gives each frame its own required content.
