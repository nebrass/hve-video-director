# Optional illustration footage (ADR-012)

Read after an explicit yes. A technology preference is not a render order. A pre-existing
movie is still `supplied`. No new mode, runtime, director key, brief field or setup dependency.
The director runs these commands from a trusted installation, never from inspected sources.
Restore absolute bindings each time. Use the existing six checkpoints.

## Phase 1 — scope and timing

```bash
TOOL="$SKILL_DIR/scripts/render_blender.py"
python3 "$TOOL" --project-dir "$PROJECT_DIR" enable --confirmed
python3 "$TOOL" --project-dir "$PROJECT_DIR" probe
```

`enable` is once per explicit opt-in, not a resume command. New projects default to **latest
stable**, not a fixed example release. After opt-in, `probe`, `sample` and `render` consult
the public Blender distribution index (metadata only, no project data) and probe trusted
PATH and conventional installations. For local-only or offline work pass `--offline` on
each command. When offline or lookup fails, select the newest installed stable numerically
and report that the official latest is unverified. Never suggest an alpha, beta, RC or daily
build. If the published stable is unavailable, disclose the newest detected LTS fallback
before sampling. If neither is available, show the official installation option or an
alternative. Only a user-selected trusted executable should set `--blender`; it overrides
automatic selection, not a project lock. Never run a binary found in an untrusted checkout. Inspect the
reported build; the executable must run the packaged entry point. Treat Intel Mac, ARM,
containers, virtual machines and headless graphics as feature checks, not guarantees.
WSL uses Linux binaries; a Windows machine is a separate target, never a drive-letter
substitution. No working target: show a concrete 2D, earned Three.js or supplied alternative.
Do not install software, downgrade quality or assume a CPU fallback.
For automatic choice among explicitly authorized devices or connected machines use
[measured targets](blender-targets.md) instead of the local `sample`/`render` commands.
For a manual transfer use the [portable worker handoff](blender-worker.md). Neither
connected route needs a local Blender. Skip the local probe when only remote is requested.

Use actual perspective, material or occlusion needs. Keep existing camera names, record a
considered but rejected browser runtime as usual. A generated hero consumes the same budget
once. In the approved frame write e.g. `- capture: blender`, `- blender_shot: layers`,
`- clip: public/clips/scene-00-layers.mp4`, `- clip_in: 0`, `- clip_out: 3`,
`- speed: 1`, `- clip_audio: none`. Preserve 1-based frame vs 0-based scene naming.
Use a unique lowercase slug independent of order, and a separate output per shot. Keep
the communication goal and intended geometry/event order in the frame, claim links only
in the existing private research record. No source documents, labels, UI or private data
enter Blender. This producer builds only procedural geometry.

At storyboard approval show the exact slug list, preset, intended motion, quality, timing,
target and time limit. Record decisions in the Decision Log. Only after the user's answer,
pass the **complete** selected map to `approve --confirmed` on JSON stdin. Example for one
1920×1080 frame (not defaults):

```json
{"layers":{"preset":"architecture","move":"exploded","safe_pixels":[96,80,1800,990],"accent":"56dec3","seed":7,"fps":30,"samples":12,"backend":"CPU","devices":[],"seconds":300}}
```

`architecture` separates stacked assemblies, `fly-through` passes through two portals toward two more,
`request-hit` and `request-miss` return from cache or visit storage first, `dashboard`
reveals an illustrative surface. Use `push-in`, `arc`, `parallax`, `flight` or `exploded`
as the producer move corresponding to the approved intent. Do not make ordinary routing
3D when the flat diagram explains it. Keep mockup tilt caps and cut to real, stationary
footage for a UI task. Keep crisp labels in HTML and off moving targets unless tracked.
`safe_pixels` is the critical subject's rectangle in canvas pixels (left, top, right,
bottom); derive from actual occluders, not a mandatory caption band. Protect text, not
empty space. Preserve the final reading hold; carry subtle ambient motion through the seam.

`fps` is a constant source rate (12–60); normalize to silent CFR30 with explicit sRGB
transfer, BT.709 matrix and primaries. Delivery length is `(clip_out - clip_in) / speed`.
The next frame owns the transition. Supply source through `clip_out + speed × D` for an
outgoing dissolve, otherwise through `clip_out`; round **up** to whole delivery frames.
Do not count the handle twice. A 3 s slot at 1× followed by a medium dissolve needs 111
source frames at 30 fps, not 90. Recheck the final ledger and reopen changed shot timings.

## Phase 2 — motion draft; Phase 3 — final

After Phase 1 is stamped, run `sample` first. Use the exact authorized backend and
device indices from the current probe, not a presumed device zero. CPU and EEVEE take
an empty list. Metal, OptiX, CUDA, HIP and oneAPI use uppercase backend IDs. A configured
device is not proof of use. Report unknown activity as unknown. EEVEE must render a real
sample on the target. Compare elapsed setup and measured frame cost against the authorized
`seconds` limit before rendering. That one limit covers discovery, rendering, encoding and
validation of an attempt. If it will not fit, offer a narrower scope.

```bash
python3 "$TOOL" --project-dir "$PROJECT_DIR" sample layers --stage draft
python3 "$TOOL" --project-dir "$PROJECT_DIR" render layers --stage draft
python3 "$TOOL" --project-dir "$PROJECT_DIR" check layers --stage draft
```

Review `.hve/blender/layers/draft/preview.mp4` and the actual camera audit in the private
cache. Motion approval uses the Phase-2 checkpoint. This is not observed product evidence;
only wholly illustrative rows may say `n/a - authored illustration`. For Phase 3 repeat
the three commands using `--stage final` after reconciling `DESIGN.md` lighting, palette,
overlay geometry and actual captions. A changed approved option returns to shot approval;
never silently substitute a different preset. Render before packet dispatch. Only the
accepted final MP4 goes in `public/clips/`. Private caches contain editable `shot.blend`,
numbered images and `response.json`. Never execute a supplied or worker-returned blend.

## Resume and revocation

The first successful sample or publication records the exact Blender release in private
`.hve/blender/runtime.json`. Reuse it for the rest of the project. If unavailable, restore
that version or start a new workspace for an upgrade. Never change a version mid-project.
`release --platform linux-x64.tar.xz` returns the project release (otherwise current stable),
the official URL and SHA-256 for an authorized blank Linux notebook. It does not download,
install, transfer or launch anything. Respect local-only restrictions; omit this online query.

Read `status --json` → `blender` and use normal `require` and `stamp`. A changed shot or
missing decision, including edited frame prose, reopens Phase 1, a pending/changed draft Phase 2, and a changed design or
final Phase 3. Reuse unchanged approved shots. With a changed selection revise the board
and submit the complete remaining set; for full revocation use `decline --confirmed`,
replace its bindings with the user-approved alternative and revisit the affected checkpoints.
Never erase state to repair freshness. Failed retakes preserve the previous movie but leave
the attempt pending. Frames from a reported CPU fallback are discarded, never resumed.
Do not clear markers manually. Recheck retimed seams, research evidence,
subtitle clearance and the decoded film with the existing Phase-4/5 gates.
