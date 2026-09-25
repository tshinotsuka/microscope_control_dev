#!/usr/bin/env python3
"""noise_signature.py -- classify per-channel noise from a ScanImage TIFF.

Discriminates three mechanisms that look alike by eye ("flicker"):
  STRIPE : narrowband fold (40 MHz / 2f leaking through decimation) -> sharp
           off-DC peak in the spatial spectrum. Peak kx is converted to a BEAT
           FREQUENCY in Hz via the pixel dwell. If Ch2 beat ~= 2x PMT beat, the
           lock-in is leaking 2f.
  GRAIN  : broadband noise fold (lock-in output LPF too wide / absent) -> flat
           spatial spectrum, no peak.
  DRIFT  : whole-frame brightness wander (lock-in reference phase / DC) ->
           frame-mean variance >> white-noise expectation (common-mode index).
Also reports cross-channel correlation of frame means (common-source test) and
stripe crawl rate (phase advance per frame; 0 = fixed pattern).

usage:
  python noise_signature.py RUN_00001.tif                 # 4ch interleaved, dwell from SI metadata
  python noise_signature.py RUN_00001.tif --nch 4 --dwell-us 4.1 --max-frames 1000
  python noise_signature.py --selftest                    # synthetic ground-truth check
env: mcd-quicklook (numpy + tifffile).
"""
import argparse
import math
import sys

import numpy as np

STRIPE_SNR = 20.0     # off-DC peak / median  -> stripe if above
CMI_DRIFT = 10.0      # frame-mean var / white expectation -> drift if above
FLAT_GRAIN = 0.6      # spectral flatness (0..1)  -> grain if above and no stripe


# ----------------------------------------------------------------- analysis
def analyze_channel(X, dwell_s, line_s):
    """X: (T,H,W) float. Returns dict of signatures."""
    T, H, W = X.shape
    m = X.reshape(T, -1).mean(axis=1)                    # frame mean time series
    R = X - X.mean(axis=0, keepdims=True)                # remove static structure

    # --- spatial spectrum of the residual (avg over frames) ---
    F = np.fft.fft2(R, axes=(1, 2))
    P = (np.abs(F) ** 2).mean(axis=0)
    P = np.fft.fftshift(P)
    cy, cx = H // 2, W // 2
    mask = np.ones_like(P, bool)
    mask[cy - 2:cy + 3, cx - 2:cx + 3] = False           # blank DC neighbourhood
    Pm = P[mask]
    peak_idx = np.argmax(np.where(mask, P, -np.inf))
    py, px = np.unravel_index(peak_idx, P.shape)
    peak = P[py, px]
    med = np.median(Pm)
    peak_snr = peak / med if med > 0 else np.inf
    # sub-bin refinement along the fast axis (3-point parabola on log power);
    # the FFT bin is 1/W cycles/px, too coarse for a clean 2f ratio test
    px_ref = float(px)
    if 0 < px < W - 1:
        l, c, r = (math.log(P[py, px - 1] + 1e-30), math.log(peak + 1e-30),
                   math.log(P[py, px + 1] + 1e-30))
        den = l - 2 * c + r
        if den < 0:
            px_ref = px + 0.5 * (l - r) / den
    kx = (px_ref - cx) / W                                # cycles / px (fast axis)
    ky = (py - cy) / H                                    # cycles / line (slow axis)
    # spectral flatness on off-DC region
    logP = np.log(Pm + 1e-30)
    flatness = math.exp(logP.mean()) / (Pm.mean() + 1e-30)

    # --- beat frequency implied by the stripe (fast axis) ---
    f_beat = abs(kx) / dwell_s if dwell_s else float("nan")
    f_slow = abs(ky) / line_s if line_s else float("nan")

    # --- crawl: phase advance of the peak coefficient per frame ---
    Fs = np.fft.fftshift(F, axes=(1, 2))
    coef = Fs[:, py, px]
    if T > 2 and np.all(np.abs(coef) > 0):
        dphi = np.angle(coef[1:] * np.conj(coef[:-1]))
        crawl = abs(float(np.median(dphi))) / (2 * math.pi)   # |cycles / frame| (direction not diagnostic)
    else:
        crawl = float("nan")

    # --- common-mode (drift) index ---
    var_pix = R.var(axis=0).mean()                        # mean per-pixel temporal var
    white_expect = var_pix / (H * W)                      # frame-mean var if white
    cmi = m.var() / white_expect if white_expect > 0 else np.inf

    # --- classify ---
    if peak_snr >= STRIPE_SNR:
        label = "STRIPE"
    elif cmi >= CMI_DRIFT:
        label = "DRIFT"
    elif flatness >= FLAT_GRAIN:
        label = "GRAIN"
    else:
        label = "mixed/weak"

    return dict(label=label, peak_snr=peak_snr, kx=kx, ky=ky, f_beat_hz=f_beat,
                f_slow_hz=f_slow, crawl_cyc_per_frame=crawl, flatness=flatness,
                cmi=cmi, frame_mean=m)


def report(res, nch):
    print("=" * 78)
    print(f"{'ch':>3} {'label':<10} {'peakSNR':>8} {'kx[c/px]':>9} {'beat[kHz]':>10} "
          f"{'crawl[c/fr]':>11} {'flat':>5} {'CMI':>7}")
    print("-" * 78)
    for c in range(nch):
        r = res[c]
        print(f"{c:>3} {r['label']:<10} {r['peak_snr']:>8.1f} {r['kx']:>9.4f} "
              f"{r['f_beat_hz']/1e3:>10.2f} {r['crawl_cyc_per_frame']:>11.4f} "
              f"{r['flatness']:>5.2f} {r['cmi']:>7.1f}")
    print("-" * 78)
    # cross-channel common-source test
    M = np.stack([res[c]["frame_mean"] for c in range(nch)])
    C = np.corrcoef(M)
    print("frame-mean cross-correlation (common-source test; ~0 = independent):")
    for c in range(nch):
        print("   " + " ".join(f"{C[c, j]:6.2f}" for j in range(nch)))
    # 2f test between stripe channels
    beats = {c: res[c]["f_beat_hz"] for c in range(nch) if res[c]["label"] == "STRIPE"}
    if len(beats) >= 2:
        cs = sorted(beats)
        print("stripe beat ratios (2.0 => 2f feedthrough on the higher one):")
        for i in cs:
            for j in cs:
                if j > i and beats[i] > 0:
                    print(f"   ch{j}/ch{i} = {beats[j]/beats[i]:.2f}")
    print("=" * 78)


# ----------------------------------------------------------------- loading
def load_tif(path, nch, max_frames):
    import tifffile
    with tifffile.TiffFile(path) as tf:
        n = len(tf.pages)
        n = min(n, max_frames * nch) if max_frames else n
        pages = tf.asarray(key=range(n)).astype(np.float64)
        dwell = line = None
        try:
            fd = (tf.scanimage_metadata or {}).get("FrameData", {})
            dwell = float(fd.get("SI.hScan2D.scanPixelTimeMean", np.nan))
            line = float(fd.get("SI.hRoiManager.linePeriod", np.nan))
            if not math.isfinite(dwell):
                ppl = float(fd.get("SI.hRoiManager.pixelsPerLine", np.nan))
                ff = float(fd.get("SI.hScan2D.fillFractionTemporal", 1.0))
                dwell = line * ff / ppl
        except Exception:
            pass
    frames = [pages[c::nch] for c in range(nch)]
    return frames, dwell, line


# ----------------------------------------------------------------- selftest
def selftest():
    """Ground truth: ch0 crawling stripe (beat f), ch1 grain, ch2 stripe at 2f, ch3 drift."""
    rng = np.random.default_rng(0)
    T, H, W = 200, 128, 128
    dwell, line = 4.1e-6, 128 * 4.1e-6 / 0.9
    x = np.arange(W)[None, None, :]
    t = np.arange(T)[:, None, None]
    base = 100 + 20 * np.sin(np.linspace(0, 6, W))[None, None, :] * np.ones((1, H, 1))
    shot = lambda: rng.normal(0, 3, (T, H, W))
    kx0, kx2 = 0.05, 0.10                                  # ch2 = 2x ch0 (2f)
    ch0 = base + 8 * np.sin(2 * math.pi * (kx0 * x + 0.10 * t)) + shot()
    ch1 = base + rng.normal(0, 8, (T, H, W))               # broadband grain
    ch2 = base + 8 * np.sin(2 * math.pi * (kx2 * x + 0.20 * t)) + shot()
    ch3 = base * (1 + 0.10 * np.sin(2 * math.pi * t / 40.0)) + shot()   # global drift
    frames = [ch0, ch1, ch2, ch3]
    res = {c: analyze_channel(frames[c], dwell, line) for c in range(4)}
    report(res, 4)
    exp = ["STRIPE", "GRAIN", "STRIPE", "DRIFT"]
    got = [res[c]["label"] for c in range(4)]
    ratio = res[2]["f_beat_hz"] / res[0]["f_beat_hz"]
    ok = got == exp and abs(ratio - 2.0) < 0.08 and abs(res[0]["crawl_cyc_per_frame"] - 0.10) < 0.02
    print(f"SELFTEST expected {exp}\n         got      {got}  beat ratio ch2/ch0={ratio:.2f}  "
          f"crawl ch0={res[0]['crawl_cyc_per_frame']:.3f}")
    print("SELFTEST", "PASS" if ok else "FAIL")
    return 0 if ok else 1


def main():
    ap = argparse.ArgumentParser(description="per-channel noise signature (stripe/grain/drift)")
    ap.add_argument("tif", nargs="?", help="ScanImage .tif (channels interleaved)")
    ap.add_argument("--nch", type=int, default=4)
    ap.add_argument("--dwell-us", type=float, default=None, help="override pixel dwell [us]")
    ap.add_argument("--line-us", type=float, default=None, help="override line period [us]")
    ap.add_argument("--max-frames", type=int, default=1000, help="frames per channel to analyze")
    ap.add_argument("--selftest", action="store_true")
    a = ap.parse_args()
    if a.selftest:
        sys.exit(selftest())
    if not a.tif:
        ap.error("tif required (or --selftest)")
    frames, dwell, line = load_tif(a.tif, a.nch, a.max_frames)
    if a.dwell_us:
        dwell = a.dwell_us * 1e-6
    if a.line_us:
        line = a.line_us * 1e-6
    print(f"file {a.tif}\nframes/ch {frames[0].shape[0]}  shape {frames[0].shape[1:]}  "
          f"dwell {dwell*1e6 if dwell else float('nan'):.3f} us  line {line*1e6 if line else float('nan'):.1f} us")
    res = {c: analyze_channel(frames[c], dwell, line) for c in range(a.nch)}
    report(res, a.nch)


if __name__ == "__main__":
    main()
