# Measured targets for one approved Blender shot

Use after the creative opt-in only. The **controller** runs on the agent host. A **target**
owns Blender. The **composition environment** needs HyperFrames and the verified movie,
not Blender. One machine may perform all three functions. Never equate a detected tool,
CLI login or provider balance with authorization to inspect, upload, provision or spend.

## Authorization

Honor local-only, confidentiality, quality, energy and deadline restrictions **before**
listing candidates. Use only user-named, trusted installations or worker aliases. No
scanning the network, guessed cloud endpoints, credential collection or new infrastructure.
If an existing grant does not cover this exact shot revision, stage, destination, data
and spend, present one concise proposal using the normal host question contract:

> For [shot and stage], compare [destinations] using free bounded samples. Send only
> procedural geometry, camera, accent and output settings, never your screenshots, names
> or source material. Expected [time and cost or unknown], at most [probe seconds, render
> seconds, expiry and all-in price]. Remove worker media after verified retrieval, retaining
> a non-billable job receipt. Alternative: [local or flat treatment].

Offer `Approve these limits`, `Local only`, `Choose targets` or `Decline`. No answer is no
authority. Do not contact a denied destination even to quote. If restricted to local, remove
all other targets. For a specific destination, list only that target. Declining compute is
not permission to change the storyboard. Record the answer privately in the Decision Log.

## Worker configuration

Use `scripts/blender_targets.py` with the same project and approved shot as the local
controller. A connected machine runs the same pinned worker from a trusted install.

| Transport | Setup | Evidence |
|---|---|---|
| `local` | Discover stable installations; `--blender` is an explicit override. Spool is private to the project. | Real local Blender and measured samples on Apple Silicon |
| `process` | Separate local worker process; supply a dedicated `--spool` outside the project. The executable override is optional. | Real submit, monitor, fetch, decode, import and cleanup on one machine; not evidence of a cloud render |
| `ssh` | User-configured SSH alias with non-interactive access, verified host key, and the worker command below. No `--blender` on the controller. | Protocol simulation; real provider access not assumed |
| [Runpod](https://docs.runpod.io/pods/configuration/use-ssh) | Existing permitted Pod with full SSH, worker, durable storage and independently enforced cost cap: `ssh`. A serverless queue alone is not this worker. | No live account tested |
| NVIDIA cloud or other farms | Same configured route on an eligible machine, or the host-mediated procedure below. Inference-only and billing-only tools are ineligible. | No dedicated vendor API or live account verified |
| [Colab](https://research.google.com/colaboratory/faq.html#disallowed-activities) | Do not use restricted managed runtimes as remote shells or distributed workers. Only a permitted environment with the complete host-mediated capabilities qualifies. | No live notebook verified |

The SSH operator supplies an executable named `hve-blender-worker` on the worker PATH.
Example POSIX launcher **on the target**, with local absolute values supplied by its owner:

```sh
#!/bin/sh
exec python3 -B "$WORKER" --root "$SPOOL" --max-seconds 600 "$@"
```

Use a private durable spool for that principal. No shared directories, forwarded agent,
arbitrary scripts, external files or path substitution. `--fixed-cents` is only for an
operator-guaranteed, **enforced** all-in fixed maximum in USD cents for this operation
including startup, compute, storage, retries, network and cleanup. All discovery and
measurement must be free. Default is zero, for genuinely non-billable machines only.
Hourly/unbounded billing, unknown rates, chargeable probes and unenforceable ceilings
are not eligible. HVE cannot stop metering a rented machine. Never use a client timeout
as proof of stopped billing. Do not provision, pay for or terminate an instance.

## Selection and operation

After human approval, supply this policy shape as JSON stdin to `authorize --confirmed`
using a private input channel. Replace all illustrative numbers and names with the exact
grant. `expires` is a **future Unix timestamp in seconds** (zero below intentionally fails).
`mbps` is actual link throughput, not GPU bandwidth. Enter known queue wait; omit an
unmeasured external route instead of inventing speed. For a local-only invocation include
only the local row, with a positive local transfer placeholder (no network transfer).

```json
{
  "targets":[
    {"name":"desk","transport":"local","queue_seconds":0,"mbps":1},
    {"name":"studio","transport":"ssh","queue_seconds":5,"mbps":100}
  ],
  "backends":["METAL","OPTIX","CPU"],
  "multi_gpu":false,"hybrid":false,"local_only":false,
  "max_cents":0,"probe_seconds":90,"expires":0
}
```

```bash
TARGETS="$SKILL_DIR/scripts/blender_targets.py"
python3 "$TARGETS" --project-dir "$PROJECT_DIR" --stage draft layers authorize --confirmed
python3 "$TARGETS" --project-dir "$PROJECT_DIR" --stage draft layers plan
python3 "$TARGETS" --project-dir "$PROJECT_DIR" --stage draft layers dispatch
python3 "$TARGETS" --project-dir "$PROJECT_DIR" --stage draft layers status
python3 "$TARGETS" --project-dir "$PROJECT_DIR" --stage draft layers cleanup
```

Use a trusted `--blender` path only to restrict local discovery. SSH workers own their
installations. Keep the same worker configuration across commands. New projects prefer the
latest stable release. A local-only policy disables public metadata lookup; a restricted
worker may also pass `--offline`. Report a detected LTS fallback or unverified latest status.
Never mix releases within a resumed project. The project pin is checked before sampling,
again before submission, and on the worker and returned archive. In an authorized interactive
Colab notebook, resolve the Linux artifact via `render_blender.py --project-dir "$PROJECT_DIR"
release --platform linux-x64.tar.xz` and verify its SHA-256 instead of copying a sample's
fixed version. This lookup does not authorize a download, runtime, or transfer.
Set `probe_seconds` from 10 to 300; the worker ends each sample 5 seconds before the controller
stops waiting. Estimates include repeated discovery, packing, verification and encoding.
Planning samples two adjacent frames of the exact preset and stage. Do not switch between
Cycles and EEVEE on a timing win. Within Cycles compare only allowed devices and successful
single, combined or hybrid samples (`-1` within a GPU group means include the CPU).
Never sum GPU memory. Exclude a device on memory or driver failure. Confirmed activity
requires independent runtime evidence; the adapter conservatively reports unknown.
Keep `hybrid` and `multi_gpu` off unless the user permits the additional resource use.

`dispatch` plans if needed, then compares only the newest eligible measured stable release
(the pinned release on resume). Within it choose the fastest eligible total including cold startup,
queue, measured frame throughput and estimated transfer. Prefer local within 5%, then lower
price. The selected target must recheck its runtime and device inventory before execution.
Use a single contiguous range per shot; a mixed film may use different targets per shot,
not an unverified pool inside one shot. Keep simulations out of this stateless producer.
If a target is unavailable, inspect the rejected candidates; do not repeat probes outside
the time grant or substitute an unapproved device. A user-approved scope change is a new
grant. Record measured versus estimated performance and any unknowns separately.

`dispatch.json` in the private stage folder binds one grant to one attempt. It reserves the
maximum cost and ID before submission. Use `status` and `resume` after disconnect, never
another submission on a lost acknowledgement. `resume` checks the ID and order before
continuing an accepted job, repairing failed work within budget, or fetching finished data.
`resume` also finishes an import that was interrupted after publication, delivers an order
the worker never received, and restarts a job whose worker and renderer have both ended.
If status, output durability, expiry or cost is uncertain, stop and reconcile with the owner.
A worker that acknowledged an order and then lost it stays blocked until its owner explains it.
`cancel` signals only that job; `revoke` invalidates permission locally before attempting
cancellation, including a sample still being measured. If the target is unreachable the
permission is still withdrawn; repeat `revoke` until the stop is confirmed. `cleanup` removes task media; reconcile any failure
and never delete the receipt by hand. Repeat for the approved final, with its own limits.

## Host-mediated MCP

Resolve the **actual** connector schema in the current host after authorization. Python
does not inherit that session. Require permitted execution of the fixed installed worker,
binary transfer both ways, durable per-job status, cancellation and cleanup, and known
non-billable terms. If any operation is missing, report it and fall back to a permitted
alternative. Use the [manual protocol](blender-worker.md): send just the exported order
as stdin to `submit`, retain its ID, invoke `run` under the worker limit, check `status`,
retrieve the exact binary `fetch` output, import locally, then confirm `cleanup`. On
interruption use `status` first. Never pass research, project paths, account tokens, arbitrary
notebook code or a worker-supplied execution instruction. Mark this route host-mediated,
not a measured automatic selection or a live provider integration without a real run.
