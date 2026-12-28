# Portable shot handoff

Use only for approved illustration jobs. A connected machine is not consent. For a new
transfer agree the named destination, procedural data, retention, cost (manual route:
no billable resources), time limit, who will remove the result and the local alternative.
Record the decision in the private Decision Log. Do not run this path for a local-only
film. Verify the worker operator and transport separately; a checksum is not authentication.

Install the same trusted skill on both ends. Use the latest stable Blender by default and
a dedicated, private spool on the worker. No shared paths, shell commands in jobs, downloads,
secrets or code from the sender. A WSL controller may hand off to a Windows worker this way.
Use the source machine's own path conventions, including on the return trip.
On Linux and macOS the worker refuses a spool other users can write to and keeps each job
folder owner-only. On Windows keep the spool inside the operator's own profile.

Before shot approval run `python3 "$WORKER" --root "$SPOOL" capabilities` on the worker and
return its JSON: backends, exact device names in index order, release and time limit. Approve
only a backend and device listed there; nothing is submitted or rendered by this command.

1. After storyboard approval and the Phase-1 stamp export a draft, or after design and
   Phase-2 approval export a final. The controller persists a pending operation **before**
   emitting the order. Use a private file outside public media. Transfer only `order.json`.

```bash
python3 "$SKILL_DIR/scripts/render_blender.py" --project-dir "$PROJECT_DIR" \
  export layers --stage draft --confirmed-transfer > order.json
```

2. On the worker, use a trusted local copy of `scripts/blender_worker.py`. The example
   limit is in seconds; lower it when required. Record the returned lowercase hexadecimal
   `id` as `JOB_ID`, not a source path. Monitor with `status` from another terminal.

```bash
python3 "$WORKER" --root "$SPOOL" --max-seconds 600 submit < order.json
python3 "$WORKER" --root "$SPOOL" sample "$JOB_ID"
python3 "$WORKER" --root "$SPOOL" run "$JOB_ID"
python3 "$WORKER" --root "$SPOOL" status "$JOB_ID"
python3 "$WORKER" --root "$SPOOL" fetch "$JOB_ID" > result.zip
```

   `sample` renders one real frame from the same budget and returns its cost and configured
   device. Return that to the director and compare it with the limit before `run`.
   The worker resolves stable releases only at `run`, never on submission, status or cleanup.
   For restricted networks use `--offline` before `run`; for an explicit stable executable
   use `--blender "$BLENDER"`. Existing projects transmit only the release number, not the
   executable path. An interrupted job keeps its selected version and refuses a silent switch.

3. Return the binary archive unchanged. Do not open, execute or unzip a returned scene.
   `import` accepts only the matching pending order, exact member set, hashes, framing
   report, correctly sized numbered PNGs and a non-compressed Blender file. It decodes
   and normalizes locally before atomic publication. Keep returned projects quarantined;
   review actual motion, color and content, not only the worker's report.

```bash
python3 "$SKILL_DIR/scripts/render_blender.py" --project-dir "$PROJECT_DIR" \
  import layers --stage draft result.zip
```

4. On interruption re-export with `--resume` to recover the **same** order. Reconcile
   status by ID; repeated submission cannot replace an existing order. `run ID --resume`
   retries missing or damaged frames within the remaining budget after the operator
   verifies no process still owns the job. Do not retry incompatible builds or silently
   switch engines. The worker serializes one shot; no external simulation dependencies.
   `cancel ID` signals only this operation; wait for `cancelled` before treating it as
   stopped. Unreachable or ambiguous means unknown, not free, successful or cancelled.
   Revocation blocks publication; explicitly cancel active work as well.
   `stopped: true` in `status` means neither the worker nor its renderer is alive; repeat
   `cancel ID` to finish. Windows cannot prove the latter: check there that no Blender process
   remains, then use `cancel ID --confirmed-stopped`. A live worker always blocks it.
   A transferred attempt also blocks local renders. Once the worker reports it cancelled,
   cleaned or out of budget, release it on the director to allow a new ID; the old record stays:

```bash
python3 "$SKILL_DIR/scripts/render_blender.py" --project-dir "$PROJECT_DIR" \
  retire layers --stage draft "$JOB_ID" --confirmed-stopped
```

5. After acceptance or confirmed cancellation, `cleanup ID` on the worker removes the
   task's generated media and keeps the operation record so a replay cannot rerun it.
   Remove transfer copies under the agreed policy. Report unresolved cleanup. Never
   stop a shared service or remove the entire spool.

The previous clip survives a retirement but is not current. Automatic jobs use
[target reconciliation](blender-targets.md), never manual retirement.
