# In-vivo acquisition shakedown — runsheet

**Goal:** prove the *exact* demo pipeline (1 Hz raster ref + sustained ALS +
fixed-frame injector + 4-ch behavior + contract sidecar + QC chain) runs
end-to-end on a **head-fixed live mouse**. This is an acquisition / mechanics
shakedown, not a biology experiment.

Supersedes nothing; sibling of `demo_fixedslice_runsheet.md` (now with an animal).

---

## 0. Scope & non-goals — READ FIRST

**In scope (reversible de-risk):**
- Same 2-mode scope as the demo: galvo 1 Hz raster + ALS, frame-clock anchored.
- Injector fires deterministically at a **chosen target cycle** (e.g. #501) with **saline / vehicle**
  (or a dry trigger with no infusion). The point is the *timing mechanism on a
  live prep*, not the tracer.
- Behavior (treadmill_dir/speed) recorded in the same Data Recorder HDF5.
- Contract sidecar emitted + validated (v0.3.0), QC chain run per grab.

**Explicitly OUT of scope — do NOT collapse these in (separate later, gated phase):**
- Systemic **D2O** dosing, plasma-tracer kinetics.
- Awake / vasomotion-intact protocol, vessel-type ID.
- **fast-SRS power–SNR determination (Phase 3.2)** — needs in-vivo perfusion;
  it is its own gate *after* this shakedown.

> Rationale: the systemic-D2O / awake / SRS-power conditions are irreversible (C)
> prerequisites. A shakedown must not consume them. Inject saline, keep it
> repeatable, throw the animal-day away if needed.

---

## 1. Preflight — go/no-go gates

Do these IN ORDER. A red gate stops the session.

### G0 — rig state / overflow guard / UF (2026-07-14)
Encodes the frame-queue-overflow resolution + injector opt-in. Run the coded gate;
it asserts intent vs actual and stops on mismatch (`src/matlab/preflight.m`).
- [ ] SI restarted clean, then `rigStartup()` (or `hSI.startUpScript='rigStartup'`):
      applies `enableScanfieldDisplays=false` (display off — the overflow fix),
      `stripingEnable=true`, `logFramesPerFile=Inf`, `recordScannerFeedback=false`.
      **Each set is read back and verified** (console set can be silently ignored).
- [ ] Injector is **opt-in**. Using it this session → `injectorEnable()` (registers the
      3 UF entries; **UF is wiped on every SI restart** and does NOT persist). Not using
      it → leave UF empty. Either way UF is verified by preflight.
- [ ] **`preflight(useInjector)`** returns PASS. FAIL cases it catches:
      UF present/absent vs intent (both directions), armed cycle-period ≠ live
      (see G3), `enableScanfieldDisplays=true`, objRes mismatch, channelSave≠4ch, not idle.
- **During grab:** do NOT touch any window or change any setting (UI events preempt the
  MATLAB main thread → overflow). Do NOT delete the viewport (empty `hSelectedViewport`
  → per-frame exception in `HistogramsGui` → instant overflow).
- **Warning ≠ overflow:** `Frame processing may be too slow` alone = no frame loss,
  continue; `Frame queue overflow` = frames lost, **discard that run**.
- Production raster (3 runs clean): **12.06 Hz + pixelBinFactor=11 + display off +
  striping + save 4ch**. 16.7 Hz warns (at the ceiling); 32/64 Hz overflow.

### G1 — C1 pixel size (calibrated; **metadata-derived, no hardcoded expectation**)
- [ ] Confirm the mounted objective's `objectiveResolution` matches the calibration
      ledger `objective_calibration.yaml` (25x Olympus = **37.2**, 10x Thorlabs = 44.85).
      If it reads **15** → uncalibrated (classData shadowing an MDF scalar edit); fix per
      the C1 SOP (live property is the knob) and fully restart SI.
- [ ] Acquire a raster, then verify — **µm/px is zoom-dependent, so there is NO fixed
      expected value**; check X/Y isotropy and that objRes matches, not a constant:
  ```powershell
  python dump_si_metadata.py "<raster>_00001.tif" --json c1_ref_raster.json
  python -c "import json; d=json.load(open('c1_ref_raster.json')); s=d['imaging_scanfields'][0]; xy=s.get('um_per_px_xy') or s['um_per_px_xcheck']; fov=s.get('fov_um_xy'); o=d['checks']['objectiveResolution']['value']; print(f'objRes={o}  um/px={xy[0]:.4f}/{xy[1]:.4f}  isotropic={s.get(\"isotropic\")}  FOV={fov}')"
  ```
  **GO when:** objRes matches the ledger for the mounted objective AND X/Y isotropic.
  The zoom sets µm/px (e.g. zoom×3 → 1.308 µm/px, FOV 167 µm; zoom×1 25x → 0.981).
  **Freeze** the snapshot into the contract. **Figures MUST be metadata-derived**
  (`--px-per-um` hardcodes — 1.1 / 0.981 / 0.908 — are ALL wrong once zoom changes).

### G2 — C4 EMI floor (NO animal)
- [ ] Record **scanner-OFF** (galvo parked) and **scan-ON ALS, no animal** .h5.
- [ ] Quantify treadmill RMS in idle vs scan window (+ FFT for scan-locked peaks).
- **GO when:** you KNOW the EMI floor amplitude and whether expected locomotion
  rises above it. If EMI dominates, behavior is provisional this session —
  acquisition still proceeds, behavior interpretation is gated downstream.
- (Mitigation if pursued: shield/twist/differential the encoder lines, star-GND,
  route away from galvo drivers; or notch the scan-synchronous EMI.)

### G3 — sync / injector arm
- [ ] `WaveformGenerator 'TrigLegato130-2'` Removed in Resource Config (D3.2 free).
- [ ] framesPerSlice: **`Inf` for ALS sustained** (Gate①); **finite N for raster**
      (e.g. 15000). Both valid — do not force Inf on a raster grab.
- [ ] `injectorEnable()` done (UF present — wiped on every SI restart).
- [ ] In `syncControlPanel`: enter the **target cycle # directly** (panel stores N=target−1).
      **For large N, lower `R (Hz)`** so the buffer stays small
      (buffer = N × cycle_period × R; N=3000/R=1e5 ≈ 144 MB → **R=2000 ≈ 2.9 MB**).
- [ ] **Apply & Arm.** Confirm the `[sync] armed … cyc XX.XX ms` line shows the
      **live cycle period** (i.e. armed at the rate you will actually scan at).
- [ ] **Do NOT change scan rate after arming.** The buffer delay is baked in *seconds*,
      so a rate change lands the pulse on a different cycle **with no warning**
      (2026-07-14: armed at 16.7 Hz then scanned at 12.06 Hz → landed #2202, not #3001).
      If you must change it: **Apply & Arm again.** The panel's STALE banner now compares
      cycle period too, and `preflight` asserts armed vs live.
- [ ] **Dry-fire**: single clean pulse, `n_edges = 1`, lands at the **target cycle**
      (verify against frame_clock, not just the delay), before touching the animal.

### G4 — fluidics
- [ ] Legato130 loaded with **saline / vehicle**, tubing primed, no air.
- [ ] Note tube dead-volume + pump rise (stays as `physical_delay_offset_s = null`
      until separately calibrated — do NOT fold into t0).

### G5 — animal (head-fixed)
- [ ] Habituated / headplate clamp seated, treadmill free-spins.
- [ ] Objective coupling (water/immersion), window clean, depth set.
- [ ] Eye protection; ASR/anesthesia state per protocol.

### G6 — disk / naming
- [ ] Dataset: `<modality>/<YYYYMMDD>_sub-XX_ses-YY/raw/`
      (modality folder UPPERCASE for SRS; `2photon` for 2PE).
- [ ] Naming: `sub-XX_ses-YY_cond-<c>_run-<NN>_NNNNN`.
- [ ] Recorder **Auto-Start ON**; plan to **stop 2–3 s after grab end** (C3 margin —
      avoids the scnnr/recorder tail clip).

---

## 2. Acquisition order (per run)

1. **1 Hz raster reference** (`_00001`) — anatomy + pixel-size anchor.
   - First run only: re-run the G1 dump verify on this raster (confirms the rig
     state, not just a stale file).
2. **Sustained ALS grab** (`_0000X`) — recorder Auto-Start → scan start →
   injector auto-fires at the target cycle → let it run → **stop recorder 2–3 s after
   the grab**. Behavior records in the same HDF5.
3. Repeat (2) for N runs. New raster ref if the field moved.

---

## 3. Per-grab QC (at rig, `mcd-quicklook`)

QC chain (PMT cycle count from file size, never load the 160 MB pmt.dat):
```
diag_ttl.py        -> single clean injector edge, n_edges = 1
als_inject_align.py-> inject_cycle = 501, head_pad measured, n_cycles ≈ commanded
sweep_quality.py   -> pp flat / PASS
```
Emit + validate the contract sidecar (v0.3.0; recorded_channels auto-includes
behavior; als_datafile stored as basename):
```powershell
python make_trigger_sync.py "<grab>.h5" als --als-datafile "<grab>" --n-cycles-commanded <N> --schema ..\..\schemas\trigger_sync.schema.json
```
**Expect:** `[validate] OK`, `inject_cycle 501`, `n_cycles = N`, 4 recorded_channels.

Eyeball figures (analysis side, `ivwib`): F1 `fig_sync_panel`, F2 `fig_als_content`,
F3 `fig_als_raster_overlay`. **Until G1 PASS this session, pass `--px-per-um 1.1`.**

---

## 4. Known issues carried in

- **frame queue overflow** — per-frame MATLAB display rendering is the bottleneck
  (not disk/GPU). Mitigated by G0 (display off + striping + viewport kept). Warning
  alone ≠ frame loss; overflow = discard the run. See `frame_queue_overflow_analysis.md`.
- **injector cycle-period staleness** — arming then changing scan rate lands the pulse
  on the wrong cycle silently. Re-arm after any rate change (G3); preflight asserts it.
- **C1 pixel size** — closed; **µm/px is zoom-dependent** (no fixed expected value).
  Figures must be metadata-derived; `--px-per-um` hardcodes are all wrong once zoom changes.
- **Behavior EMI** — scan-correlated (G2); treat locomotion as provisional until
  the floor is characterized/mitigated. No-animal baseline lives in preflight.
- **physical_delay_offset_s = null** — tube/pump delay uncalibrated; applied
  downstream only, never folded into t0.
- **scnnr tail clip** — benign; recorder 2–3 s margin (C3) is the mitigation.
- **UF not persisted** — wiped on every SI restart; `injectorEnable()` each session,
  verified by preflight (else injector silently never fires).

---

## 5. Offload (NAS currently unavailable)

Rig (NAS-disconnected by design) → **takan** (USB / network) → NAS when access
returns. Additive robocopy, single-line PowerShell (backtick continuation, never
`^`), `/E /XO`, no `/MIR`. HDD `L:` = copy #3 (3-2-1), additive only, normally
disconnected.

---

## 6. Abort / troubleshoot

| symptom | likely cause | action |
|---|---|---|
| inject not at target cycle | N≠target−1, arm missed, or **rate changed after arm** | re-arm (Apply & Arm), dry-fire, recheck N=target−1; verify armed cyc = live |
| inject lands early/late by a fixed factor | armed cycle period ≠ scan rate (buffer baked in seconds) | Apply & Arm at the actual scan rate; preflight/STALE now catches this |
| `Frame queue overflow` | per-frame display rendering; or window touched / viewport deleted mid-grab | display off (G0), don't touch windows, keep viewport; lower fps/bin if persists |
| `Frame processing may be too slow` (warning only) | at the per-frame ceiling | no frame loss — continue; lower fps/bin for margin |
| injector never fires (no `[sync] armed`) | UF wiped by SI restart | `injectorEnable()`; preflight(true) must PASS |
| no frame_clock cycles | D0.0→AI6 loopback / single-frame ref | expected on the raster ref; ALS grab must show 125 Hz |
| behavior = pure EMI | scanner pickup (G2) | flag behavior provisional; continue acquisition |
| recorder tail clip | stopped too early | stop 2–3 s after grab |
| objectiveResolution = 15 | uncalibrated (classData shadow) | fix per G1 (live property), full SI restart |

---

## After the shakedown

Once a run cleanly passes §3 with an animal in place, the acquisition contract is
demonstrated in-vivo. **Next gated phase (separate runsheet):** SRS SNR / fast-SRS
power determination (Phase 3.2) and the systemic-D2O science protocol — none of
which this shakedown consumes.
