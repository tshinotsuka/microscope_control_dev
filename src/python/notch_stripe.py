#!/usr/bin/env python3
"""notch_stripe.py -- remove asynchronous (crawling) stripes from a ScanImage channel by a
per-frame 2D spectral notch, preserving static image content.

Method
  X_t = M + R_t   (M = per-pixel temporal mean = static structure; R_t = residual)
  notch is applied to R_t only, at the 4 bidi-symmetric bins (+-kx, +-ky) of the tone,
  window +-NB bins; then X_t' = M + IFFT(notched FFT(R_t)).
  -> static content at the notched frequency is untouched; only the time-varying part
     (the crawling stripe) is removed.
Notch location is auto-detected from the mean residual spectrum as the strongest
ASYNCHRONOUS peak (phase crawls frame to frame); scan-locked (fixed) peaks are ignored.

usage
  python notch_stripe.py RUN.tif --ch 2                    # auto-detect, write *_ch2_notched.tif + report
  python notch_stripe.py RUN.tif --ch 2 --kx 0.0153 --ky -0.3727   # manual location
  python notch_stripe.py RUN.tif --ch 2 --dry-run          # detect + metrics only
  python notch_stripe.py --selftest
"""
import argparse
import math
import os
import sys

import numpy as np


# ----------------------------------------------------------------- core
def residual(X):
    M = X.mean(axis=0, keepdims=True)
    return M, X - M


def mean_spectrum(R):
    F = np.fft.fftshift(np.fft.fft2(R, axes=(1, 2)), axes=(1, 2))
    return F, (np.abs(F) ** 2).mean(axis=0)


def detect_crawling_peak(R, min_crawl=0.02, min_snr=8.0, n_try=12, near=None, rad=(2, 8)):
    """Return (kx, ky, snr, crawl) of the strongest asynchronous peak, or None.
    near=(kx,ky): restrict the search to +-rad bins (kx, ky) around it (tone tracking)."""
    T, H, W = R.shape
    F, P = mean_spectrum(R)
    cy, cx = H // 2, W // 2
    work = P.copy()
    work[cy, cx] = -np.inf
    if near is not None:
        keep = np.zeros_like(work, bool)
        for sx in (+1, -1):
            for sy in (+1, -1):
                px = int(round(cx + sx*near[0]*W)); py = int(round(cy + sy*near[1]*H))
                keep[max(0, py-rad[1]):py+rad[1]+1, max(0, px-rad[0]):px+rad[0]+1] = True
        work[~keep] = -np.inf
    med = np.median(P[np.isfinite(work)])
    for _ in range(n_try):
        idx = int(np.argmax(work))
        py, px = np.unravel_index(idx, P.shape)
        if not np.isfinite(work[py, px]):
            break
        snr = P[py, px] / med
        if snr < min_snr:
            break
        coef = F[:, py, px]
        crawl = abs(float(np.median(np.angle(coef[1:] * np.conj(coef[:-1]))))) / (2 * math.pi)
        if crawl >= min_crawl:
            return (px - cx) / W, (py - cy) / H, float(snr), crawl
        for (yy, xx) in ((py, px), (2 * cy - py, 2 * cx - px)):
            work[max(0, yy-2):yy+3, max(0, xx-2):xx+3] = -np.inf
    return None


def bidi_alias_ky(ky):
    """Bidirectional scan: line-to-line sign flip of kx = multiplication by a ky=0.5 carrier,
    so every component at ky also appears at ky +- 0.5 (wrapped)."""
    a = abs(ky)
    return [a, 0.5 - a]


def notch_mask(H, W, kx, ky, nb=2):
    """Boolean mask (fftshifted coords) covering the 8 bins of one tone under bidi scanning:
    (+-kx, +-ky) and (+-kx, +-(0.5-|ky|))."""
    cy, cx = H // 2, W // 2
    m = np.zeros((H, W), bool)
    for kyy in bidi_alias_ky(ky):
        for sx in (+1, -1):
            for sy in (+1, -1):
                px = int(round(cx + sx * abs(kx) * W))
                py = int(round(cy + sy * kyy * H))
                m[max(0, py-nb):py+nb+1, max(0, px-nb):px+nb+1] = True
    m[cy, cx] = False                     # never touch DC
    return m


def apply_notch(X, kx, ky, nb=2):
    M, R = residual(X)
    F = np.fft.fftshift(np.fft.fft2(R, axes=(1, 2)), axes=(1, 2))
    m = notch_mask(*X.shape[1:], kx, ky, nb)
    F[:, m] = 0
    Rn = np.real(np.fft.ifft2(np.fft.ifftshift(F, axes=(1, 2)), axes=(1, 2)))
    return M + Rn, m


def apply_notch_blocks(X, kx0, ky0, nb=2, block=500, verbose=True):
    """Detect + notch per block of frames so a slowly drifting tone stays inside the window.
    The tone is tracked in a neighbourhood of (kx0, ky0); blocks where it is not found
    (below SNR) are notched at the last known position. Returns (Xn, track) with
    track = list of (frame0, kx, ky, snr, crawl)."""
    T = X.shape[0]
    Xn = np.empty_like(X)
    track = []
    kx, ky = kx0, ky0
    for f0 in range(0, T, block):
        Xb = X[f0:f0+block]
        if Xb.shape[0] < 16:
            Xn[f0:f0+block] = Xb; continue
        det = detect_crawling_peak(residual(Xb)[1], near=(kx, ky), min_snr=5.0)
        if det is not None:
            kx, ky, snr, crawl = det
        else:
            snr, crawl = float("nan"), float("nan")
        Xn[f0:f0+block], _ = apply_notch(Xb, kx, ky, nb)
        track.append((f0, kx, ky, snr, crawl))
        if verbose:
            print(f"  block {f0:6d}: kx {kx:+.4f} ky {ky:+.4f}  snr {snr:6.1f}  crawl {crawl:.3f}")
    return Xn, track


def residual_peak_after(Xn, kx=None, ky=None):
    """Honest check: strongest CRAWLING peak left ANYWHERE in the spectrum after notching
    (catches missed bidi aliases). Whole-spectrum max of noise ~ ln(16k) ~ 10 -> threshold 12."""
    return detect_crawling_peak(residual(Xn)[1], min_snr=12.0, n_try=30)


# ----------------------------------------------------------------- metrics
def amp_at(R, kx, ky):
    T, H, W = R.shape
    _, P = mean_spectrum(R)
    cy, cx = H // 2, W // 2
    px, py = int(round(cx + kx * W)), int(round(cy + ky * H))
    win = P[max(0, py-2):py+3, max(0, px-2):px+3]
    return 2.0 * math.sqrt(win.max()) / (H * W), P


def roi_timecourse(X, size=32):
    T, H, W = X.shape
    y0, x0 = H // 2 - size // 2, W // 2 - size // 2
    return X[:, y0:y0+size, x0:x0+size].reshape(T, -1).mean(axis=1)


def report(X0, X1, kx, ky, frate, label=""):
    _, R0 = residual(X0); _, R1 = residual(X1)
    a0, P0 = amp_at(R0, kx, ky); a1, P1 = amp_at(R1, kx, ky)
    n0 = math.sqrt(R0.var(axis=0).mean()); n1 = math.sqrt(R1.var(axis=0).mean())
    tc0 = roi_timecourse(X0); tc1 = roi_timecourse(X1)
    tc0d = tc0 - tc0.mean(); tc1d = tc1 - tc1.mean()
    sp0 = np.abs(np.fft.rfft(tc0d)) ** 2; sp1 = np.abs(np.fft.rfft(tc1d)) ** 2
    f = np.fft.rfftfreq(len(tc0), 1.0 / frate) if (frate and frate == frate) else np.fft.rfftfreq(len(tc0), 1.0)
    k0 = 1 + int(np.argmax(sp0[1:])); k1 = 1 + int(np.argmax(sp1[1:]))
    print(f"--- {label}")
    print(f"  tone amp at detected bin: {a0:8.2f} cts  (before)")
    rp = residual_peak_after(X1, kx, ky)
    if rp is None:
        print(f"  residual crawling peak  : none above SNR 12 anywhere in spectrum  -> removed")
    else:
        print(f"  residual crawling peak  : kx {rp[0]:+.4f} ky {rp[1]:+.4f} SNR {rp[2]:.1f} crawl {rp[3]:.3f}  -> INCOMPLETE (widen --nb or shorten --block)")
    print(f"  per-pixel noise RMS     : {n0:8.2f}  ->  {n1:8.2f}   (expected ~unchanged: stripe is a small fraction of variance)")
    print(f"  ROI(32x32) mean std     : {tc0d.std():8.3f}  ->  {tc1d.std():8.3f}   (small change expected: |ky|~0.37 => stripe averages out over lines)")
    print(f"  ROI spectrum peak       : {f[k0]:6.3f} Hz (pow {sp0[k0]:.3g})  ->  {f[k1]:6.3f} Hz (pow {sp1[k1]:.3g})")
    return dict(a0=a0, a1=a1, n0=n0, n1=n1, tc0=tc0, tc1=tc1, f=f, sp0=sp0, sp1=sp1, P0=P0, P1=P1)


def make_figure(X0, X1, met, mask, kx, ky, out_png):
    try:
        import matplotlib
        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
    except Exception as e:
        print(f"[figure skipped: {e}]")
        return
    T = X0.shape[0]; t = T // 2
    M0 = X0.mean(axis=0)
    fig, ax = plt.subplots(2, 4, figsize=(16, 8))
    v = np.percentile(M0, [1, 99])
    ax[0, 0].imshow(X0[t] - M0, cmap="gray", vmin=-3*met["n0"], vmax=3*met["n0"]); ax[0, 0].set_title("residual frame BEFORE")
    ax[0, 1].imshow(X1[t] - M0, cmap="gray", vmin=-3*met["n0"], vmax=3*met["n0"]); ax[0, 1].set_title("residual frame AFTER")
    L0 = np.log10(met["P0"] + 1); L1 = np.log10(met["P1"] + 1)
    vs = (np.percentile(L0, 5), L0.max())                       # shared scale so AFTER is comparable
    ax[0, 2].imshow(L0, cmap="magma", vmin=vs[0], vmax=vs[1]); ax[0, 2].set_title("mean residual spectrum BEFORE")
    ax[0, 3].imshow(L1, cmap="magma", vmin=vs[0], vmax=vs[1]); ax[0, 3].set_title("AFTER (notch = 4 bidi-symmetric bins)")
    yy, xx = np.nonzero(mask)
    ax[0, 3].scatter(xx, yy, s=4, c="cyan", alpha=0.5)
    ax[1, 0].imshow(M0, cmap="gray", vmin=v[0], vmax=v[1]); ax[1, 0].set_title("temporal mean (untouched)")
    ax[1, 1].imshow(X0[:, :, 64].T, aspect="auto", cmap="gray", vmin=v[0]-2*met["n0"], vmax=v[1]+2*met["n0"]); ax[1, 1].set_title("x=64 column vs frame BEFORE")
    ax[1, 2].imshow(X1[:, :, 64].T, aspect="auto", cmap="gray", vmin=v[0]-2*met["n0"], vmax=v[1]+2*met["n0"]); ax[1, 2].set_title("AFTER")
    ax[1, 3].plot(met["f"][1:], met["sp0"][1:], label="ROI mean spectrum before", lw=1)
    ax[1, 3].plot(met["f"][1:], met["sp1"][1:], label="after", lw=1)
    ax[1, 3].set_xlabel("Hz (or cycles/frame if frame rate unknown)"); ax[1, 3].set_yscale("log"); ax[1, 3].legend(fontsize=8)
    ax[1, 3].set_title("ROI(32x32) time-course spectrum")
    for a in ax.ravel()[:7]:
        a.set_xticks([]); a.set_yticks([])
    fig.suptitle(f"notch at kx={kx:+.4f} ky={ky:+.4f} (and bidi-symmetric)  |  stripe {met['a0']:.1f} -> {met['a1']:.1f} cts")
    fig.tight_layout()
    # PIL's open(fname, "w+b") can fail with EINVAL on some Windows mounts even where
    # tifffile writes fine -> render to bytes and write with a plain "wb"; last resort %TEMP%
    import io, tempfile
    buf = io.BytesIO(); fig.savefig(buf, format="png", dpi=110); data = buf.getvalue()
    for target in (out_png, os.path.join(tempfile.gettempdir(), os.path.basename(out_png))):
        try:
            with open(target, "wb") as fh:
                fh.write(data)
            print(f"[figure] {target}")
            break
        except OSError as e:
            print(f"[figure write failed at {target}: {e}]")


# ----------------------------------------------------------------- io
def load_channel(path, ch, nch, max_frames):
    import tifffile
    with tifffile.TiffFile(path) as tf:
        n = len(tf.pages)
        if max_frames:
            n = min(n, max_frames * nch)
        pages = tf.asarray(key=range(n)).astype(np.float64)
        frate = float("nan")
        try:
            fd = (tf.scanimage_metadata or {}).get("FrameData", {})
            frate = float(fd.get("SI.hRoiManager.scanFrameRate", np.nan))
        except Exception:
            pass
    return pages[ch::nch], frate


def write_movie(X0, X1, path, avg=4, block=500, gap=8, mode="residual"):
    """Side-by-side [before | after] stack for Fiji/ImageJ (axes TYX, int16).
    mode=residual: per-pixel block-mean subtracted (static structure removed) so the
    crawling stripe is visible as motion; running mean of `avg` frames halves the noise.
    mode=raw: the actual frames (stripe is buried in per-pixel noise; judge by motion)."""
    import tifffile
    T, H, W = X0.shape
    def prep(X):
        if mode == "residual":
            R = np.empty_like(X)
            for f0 in range(0, T, block):
                Xb = X[f0:f0+block]
                R[f0:f0+block] = Xb - Xb.mean(axis=0, keepdims=True)
        else:
            R = X.copy()
        if avg > 1:                                    # running mean along T
            c = np.cumsum(np.concatenate([np.zeros((1, H, W)), R], axis=0), axis=0)
            R = (c[avg:] - c[:-avg]) / avg
        return R
    A, B = prep(X0), prep(X1)
    n = min(A.shape[0], B.shape[0])
    if mode == "raw":
        # third panel: what was removed (before - after), amplified so the stripe is visible
        gain = 4.0
        D = (A[:n] - B[:n]) * gain
        out = np.zeros((n, H, 3*W + 2*gap), np.int16)
        out[:, :, :W] = np.clip(np.round(A[:n]), -32768, 32767)
        out[:, :, W+gap:2*W+gap] = np.clip(np.round(B[:n]), -32768, 32767)
        out[:, :, 2*W+2*gap:] = np.clip(np.round(D), -32768, 32767)
        tifffile.imwrite(path, out, imagej=True, metadata={"axes": "TYX"})
        print(f"[movie] {path}  ({n} frames, left=BEFORE mid=AFTER right=REMOVED x{gain:.0f}, raw, running mean {avg})")
    else:
        out = np.zeros((n, H, 2*W + gap), np.int16)
        out[:, :, :W] = np.clip(np.round(A[:n]), -32768, 32767)
        out[:, :, W+gap:] = np.clip(np.round(B[:n]), -32768, 32767)
        tifffile.imwrite(path, out, imagej=True, metadata={"axes": "TYX"})
        print(f"[movie] {path}  ({n} frames, left=BEFORE right=AFTER, {mode}, running mean {avg})")


def save_channel(path, X):
    import tifffile
    tifffile.imwrite(path, np.clip(np.round(X), -32768, 32767).astype(np.int16))
    print(f"[write] {path}  ({X.shape[0]} frames, int16)")


# ----------------------------------------------------------------- selftest
def selftest():
    rng = np.random.default_rng(1)
    T, H, W = 300, 128, 128
    frate = 11.0
    y, x = np.mgrid[0:H, 0:W]
    static = 200 + 80 * np.exp(-((x-64)**2 + (y-40)**2) / 300.0) + 40 * np.sin(x / 9.0)
    A = 31.0
    dwell, T_line, T_frame = 4.8e-6, 700e-6, 1.0/frate
    f_tone = 3190.8 + 60.0*np.arange(T)/(T-1)                  # tone drifts +60 Hz (~5 ky bins) over the run
    # true bidirectional time mapping: even lines forward, odd lines backward
    xf = np.where((y % 2) == 0, x, W - 1 - x)
    t_pix = y*T_line + xf*dwell                                 # (H,W) time within frame
    phase = np.cumsum(2*math.pi*f_tone*T_frame)                 # frame-start phase (drifting f)
    stripe = np.stack([A*np.cos(2*math.pi*f_tone[i]*t_pix + phase[i]) for i in range(T)])
    kx, ky, crawl = 3190.8*dwell, None, None
    X = static[None] + stripe + rng.normal(0, 120, (T, H, W))
    det = detect_crawling_peak(residual(X)[1])
    print("detected:", None if det is None else f"kx {det[0]:+.4f} ky {det[1]:+.4f} snr {det[2]:.1f} crawl {det[3]:.3f}")
    ok = det is not None and abs(abs(det[0]) - kx) < 0.01
    Xg, _ = apply_notch(X, det[0], det[1])                   # single global notch (drift -> residual)
    rg = residual_peak_after(Xg, det[0], det[1])
    print("global (non-tracking) notch residual:", "none" if rg is None else f"SNR {rg[2]:.1f}", "(informational)")
    Xn, track = apply_notch_blocks(X, det[0], det[1], block=50, verbose=False)
    kys = sorted(set(round(v, 3) for v in bidi_alias_ky(det[1])))
    print(f"  bidi alias pair |ky| = {kys}  (both notched)")
    met = report(X, Xn, det[0], det[1], frate, "selftest (block-wise, 8-point bidi mask)")
    static_err = np.abs(Xn.mean(axis=0) - X.mean(axis=0)).max()
    print(f"  static image change (max |diff|): {static_err:.2e}   (must be ~0)")
    # noise RMS must drop by exactly the stripe's own variance (two components, A each)
    expected_n1 = math.sqrt(max(met["n0"]**2 - (A/math.sqrt(2))**2, 0))   # one tone, RMS A/sqrt2
    rb = residual_peak_after(Xn)
    # pass criteria: detection, no crawling peak left anywhere, static content untouched,
    # and the removed energy equals the injected tone's (RMS A/sqrt2) within 3%
    ok = ok and (rb is None) and static_err < 1e-6 \
         and met["n1"] <= met["n0"] and abs(met["n1"] - expected_n1) < 0.03*met["n0"]
    print(f"  noise RMS after vs expected sqrt(n0^2 - stripe^2): {met['n1']:.2f} vs {expected_n1:.2f}")
    print("SELFTEST", "PASS" if ok else "FAIL")
    return 0 if ok else 1


def main():
    ap = argparse.ArgumentParser(description="per-frame 2D notch of crawling stripes (static content preserved)")
    ap.add_argument("tif", nargs="?")
    ap.add_argument("--ch", type=int, default=2, help="channel index (0-based, interleaved)")
    ap.add_argument("--nch", type=int, default=4)
    ap.add_argument("--max-frames", type=int, default=0, help="0 = all")
    ap.add_argument("--kx", type=float, default=None); ap.add_argument("--ky", type=float, default=None)
    ap.add_argument("--nb", type=int, default=2, help="notch half-width in bins")
    ap.add_argument("--block", type=int, default=500, help="frames per block for drift-tracking notch")
    ap.add_argument("--ntones", type=int, default=1, help="notch up to N asynchronous tones (harmonics/leftovers), strongest first")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--movie", action="store_true", help="also write side-by-side before|after stack for Fiji")
    ap.add_argument("--movie-mode", choices=["residual", "raw"], default="residual")
    ap.add_argument("--avg", type=int, default=4, help="running-mean frames for the movie")
    ap.add_argument("--out", default=None, help="output dir (default: <dataset>/work/notch if tif is under raw/, else next to tif)")
    ap.add_argument("--selftest", action="store_true")
    a = ap.parse_args()
    if a.selftest:
        sys.exit(selftest())
    if not a.tif:
        ap.error("tif required (or --selftest)")
    X, frate = load_channel(a.tif, a.ch, a.nch, a.max_frames)
    print(f"file {a.tif}\nch {a.ch}  frames {X.shape[0]}  shape {X.shape[1:]}  frame {frate:.3f} Hz")
    if a.kx is None or a.ky is None:
        det = detect_crawling_peak(residual(X)[1])
        if det is None:
            sys.exit("no asynchronous (crawling) peak found -> nothing to notch (use --kx/--ky to force)")
        kx, ky, snr, crawl = det
        print(f"auto-detected crawling peak: kx {kx:+.4f} ky {ky:+.4f}  SNR {snr:.1f}  crawl {crawl:.3f} cyc/frame"
              + (f"  (~{crawl*frate:.2f} Hz in ROI time courses)" if frate == frate else ""))
    else:
        kx, ky = a.kx, a.ky
    print(f"block-wise notch (block={a.block} frames, tracking the tone; ky drift = tone frequency drift):")
    Xn, track = apply_notch_blocks(X, kx, ky, a.nb, a.block)
    mask = notch_mask(*X.shape[1:], kx, ky, a.nb)
    kys = [abs(t[2]) for t in track if t[3] == t[3]]
    if kys:
        print(f"  |ky| range over run: {min(kys):.4f} .. {max(kys):.4f}  (drift {(max(kys)-min(kys))*X.shape[1]:.1f} bins; "
              f"sign flips = conjugate quadrant, notch covers all 8 bidi bins)")
    for i in range(1, a.ntones):
        det2 = detect_crawling_peak(residual(Xn)[1], min_snr=8.0, n_try=30)
        if det2 is None:
            print(f"tone {i+1}: no further asynchronous peak above SNR 8 -> stop"); break
        kx2, ky2, snr2, crawl2 = det2
        print(f"tone {i+1}: kx {kx2:+.4f} ky {ky2:+.4f} SNR {snr2:.1f} crawl {crawl2:.3f}"
              f"  (kx ratio to tone 1 = {abs(kx2)/max(abs(kx),1e-9):.2f}; ~integer => harmonic)")
        Xn, _ = apply_notch_blocks(Xn, kx2, ky2, a.nb, a.block, verbose=False)
        mask |= notch_mask(*X.shape[1:], kx2, ky2, a.nb)
    met = report(X, Xn, kx, ky, frate, os.path.basename(a.tif))
    print(f"  spectrum bins zeroed    : {int(mask.sum())} / {mask.size}  ({mask.mean()*100:.2f}%)")
    # raw/ is immutable by convention -> QC/preprocessing outputs go to work/notch/
    src_dir = os.path.dirname(os.path.abspath(a.tif))
    if a.out:
        out_dir = a.out
    elif os.path.basename(src_dir).lower() == "raw":
        out_dir = os.path.join(os.path.dirname(src_dir), "work", "notch")
    else:
        out_dir = src_dir
    os.makedirs(out_dir, exist_ok=True)
    stem = os.path.join(out_dir, os.path.splitext(os.path.basename(a.tif))[0])
    print(f"[out] {out_dir}")
    if a.movie:
        write_movie(X, Xn, f"{stem}_ch{a.ch}_movie_before_after.tif", a.avg, a.block, mode=a.movie_mode)
    if not a.dry_run:
        save_channel(f"{stem}_ch{a.ch}_notched.tif", Xn)
    try:
        make_figure(X, Xn, met, mask, kx, ky, f"{stem}_ch{a.ch}_notch_report.png")
    except Exception as e:
        print(f"[figure failed, data outputs unaffected: {e}]")


if __name__ == "__main__":
    main()
