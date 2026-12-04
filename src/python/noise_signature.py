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
NPEAK = 3


def _refine(P, py, px):
    """3-point parabolic sub-bin refinement on log power, both axes."""
    H, W = P.shape
    ry, rx = float(py), float(px)
    if 0 < px < W - 1:
        l, c, r = (math.log(P[py, px-1] + 1e-30), math.log(P[py, px] + 1e-30),
                   math.log(P[py, px+1] + 1e-30))
        den = l - 2*c + r
        if den < 0:
            rx = px + max(-0.5, min(0.5, 0.5*(l - r)/den))
    if 0 < py < H - 1:
        l, c, r = (math.log(P[py-1, px] + 1e-30), math.log(P[py, px] + 1e-30),
                   math.log(P[py+1, px] + 1e-30))
        den = l - 2*c + r
        if den < 0:
            ry = py + max(-0.5, min(0.5, 0.5*(l - r)/den))
    return ry, rx


def analyze_channel(X, dwell_s, line_s, frate=float('nan')):
    """X: (T,H,W) float. Returns dict of signatures."""
    T, H, W = X.shape
    m = X.reshape(T, -1).mean(axis=1)                    # frame mean time series

    # multiplicative common-mode (gain/laser/physiology) is removed BEFORE the
    # spatial analysis, otherwise drift x image-structure leaks into the residual
    # and masquerades as a stripe. Drift itself is quantified by CMI below.
    mbar = m.mean()
    if mbar > 0 and m.min() > 0.2*mbar:
        Xn = X * (mbar / m)[:, None, None]
    else:                                                # dark/near-zero channel
        Xn = X
    R = Xn - Xn.mean(axis=0, keepdims=True)              # remove static structure

    # --- spatial spectrum of the residual (avg over frames) ---
    F = np.fft.fftshift(np.fft.fft2(R, axes=(1, 2)), axes=(1, 2))
    P = (np.abs(F) ** 2).mean(axis=0)
    cy, cx = H // 2, W // 2
    work = P.copy()
    work[cy, cx] = -np.inf                               # DC only (frame-mean term)
    valid = np.isfinite(work)
    med = np.median(P[valid])
    logP = np.log(P[valid] + 1e-30)
    flatness = math.exp(logP.mean()) / (P[valid].mean() + 1e-30)

    peaks = []
    for _ in range(NPEAK):
        idx = np.argmax(work)
        py, px = np.unravel_index(idx, P.shape)
        pk = P[py, px]
        if not np.isfinite(work[py, px]) or pk <= 0:
            break
        ry, rx = _refine(P, py, px)
        kx = (rx - cx) / W                                # cycles/px   (fast axis)
        ky = (ry - cy) / H                                # cycles/line (slow axis)
        coef = F[:, py, px]
        if T > 2 and np.all(np.abs(coef) > 0):
            dphi = np.angle(coef[1:] * np.conj(coef[:-1]))
            crawl = abs(float(np.median(dphi))) / (2*math.pi)
        else:
            crawl = float("nan")
        # A*cos(...) -> two bins of |F|=A*H*W/2  =>  A = 2*sqrt(P)/(H*W)  [ADC counts]
        amp = 2.0*math.sqrt(pk)/(H*W)
        peaks.append(dict(snr=pk/med if med > 0 else np.inf, kx=kx, ky=ky,
                          fx_hz=abs(kx)/dwell_s if dwell_s else float("nan"),
                          fy_hz=abs(ky)/line_s if line_s else float("nan"),
                          crawl=crawl, amp=amp, bin=(int(py), int(px))))
        # blank this peak and its conjugate (+-2 bins)
        for (yy, xx) in ((py, px), (2*cy - py, 2*cx - px)):
            y0, y1 = max(0, yy-2), min(H, yy+3)
            x0, x1 = max(0, xx-2), min(W, xx+3)
            work[y0:y1, x0:x1] = -np.inf
    top = peaks[0] if peaks else dict(snr=0, kx=0, ky=0, fx_hz=0, fy_hz=0, crawl=float("nan"))

    # --- common-mode (drift) index ---
    Rraw = X - X.mean(axis=0, keepdims=True)
    var_pix = Rraw.var(axis=0).mean()
    noise_rms = math.sqrt(var_pix)
    white_expect = var_pix / (H * W)
    cmi = m.var() / white_expect if white_expect > 0 else np.inf

    if top["snr"] >= STRIPE_SNR:
        label = "STRIPE"
    elif cmi >= CMI_DRIFT:
        label = "DRIFT"
    elif flatness >= FLAT_GRAIN:
        label = "GRAIN"
    else:
        label = "mixed/weak"

    # --- frame-mean temporal spectrum (what drives CMI): mains aliases to
    #     |f - round(f/fr)*fr| at the frame rate; a line there = hum via ground.
    tm = {}
    if math.isfinite(frate) and frate > 0 and T > 16:
        md = m - m.mean()
        Pm_t = np.abs(np.fft.rfft(md)) ** 2
        fr_t = np.fft.rfftfreq(T, 1.0 / frate)
        Pm_t[0] = 0
        k = int(np.argmax(Pm_t))
        snr_t = Pm_t[k] / (np.median(Pm_t[1:]) + 1e-30)
        alias = {int(f): abs(f - round(f / frate) * frate) for f in (50.0, 100.0)}
        match = [f"{f}Hz->{a:.2f}Hz" for f, a in alias.items() if abs(fr_t[k] - a) < 0.1]
        tm = dict(f_hz=float(fr_t[k]), snr=float(snr_t), alias=alias, match=match)

    return dict(label=label, peak_snr=top["snr"], kx=top["kx"], ky=top["ky"],
                f_beat_hz=top["fx_hz"], f_slow_hz=top["fy_hz"],
                crawl_cyc_per_frame=top["crawl"], flatness=flatness, cmi=cmi,
                frame_mean=m, peaks=peaks, line_s=line_s, tmean=tm, H=H, frate=frate,
                noise_rms=noise_rms, P=P, mean_level=float(mbar))


def _tag(p, line_s, H=None, frate=float("nan")):
    """Hints: line-rate harmonic / bidi mirror / frame-locked harmonic / mains (crawl-consistent)."""
    tags = []
    fixed = math.isfinite(p["crawl"]) and p["crawl"] < 0.01
    if line_s:
        lr = 1.0 / line_s
        if p["fx_hz"] > 0 and fixed:
            r = p["fx_hz"] / lr
            if abs(r - round(r)) < 0.12 and round(r) >= 1:
                tags.append(f"~{int(round(r))}x line-rate")
        if abs(abs(p["ky"]) - 0.5) < 0.02:
            tags.append("bidi-mirror(line-sync)")
    across = abs(p["kx"]) < 0.01 and H
    if across:
        ncyc = abs(p["ky"]) * H                                   # cycles per frame
        mains_hit = False
        if math.isfinite(frate) and frate > 0:
            for fm in (50.0, 60.0, 100.0, 120.0):
                exp_cyc = fm * (H * line_s) if line_s else float("nan")   # cycles over imaged lines
                frac = (fm / frate) % 1.0
                exp_crawl = min(frac, 1.0 - frac)
                if abs(ncyc - exp_cyc) < 0.6 and math.isfinite(p["crawl"]) \
                        and abs(p["crawl"] - exp_crawl) < 0.05:
                    tags.append(f"MAINS {int(fm)}Hz (crawl {p['crawl']:.2f}~{exp_crawl:.2f})")
                    mains_hit = True
        if not mains_hit and fixed and abs(ncyc - round(ncyc)) < 0.15:
            tags.append(f"{int(round(ncyc))}cyc/frame frame-locked")
    if math.isfinite(p["crawl"]):
        tags.append("fixed" if fixed else "crawl")
    return " ".join(tags)


def report(res, nch):
    print("=" * 96)
    print(f"{'ch':>3} {'label':<10} {'peakSNR':>8} {'kx[c/px]':>9} {'ky[c/ln]':>9} "
          f"{'fx[kHz]':>8} {'fy[Hz]':>8} {'crawl':>7} {'flat':>5} {'CMI':>8}")
    print("-" * 96)
    for c in range(nch):
        r = res[c]
        print(f"{c:>3} {r['label']:<10} {r['peak_snr']:>8.1f} {r['kx']:>9.4f} {r['ky']:>9.4f} "
              f"{r['f_beat_hz']/1e3:>8.2f} {r['f_slow_hz']:>8.1f} {r['crawl_cyc_per_frame']:>7.3f} "
              f"{r['flatness']:>5.2f} {r['cmi']:>8.1f}")
    print("-" * 96)
    print("top peaks per channel  (fx = along-line freq via dwell; fy = across-line freq via line period)")
    for c in range(nch):
        for i, p in enumerate(res[c]["peaks"]):
            if p["snr"] < 5:
                continue
            print(f"  ch{c} #{i+1}: SNR {p['snr']:7.1f}  amp {p['amp']:7.2f} cts  kx {p['kx']:+.4f} ky {p['ky']:+.4f}  "
                  f"fx {p['fx_hz']/1e3:7.3f} kHz  fy {p['fy_hz']:7.1f} Hz  crawl {p['crawl']:.3f}  "
                  f"{_tag(p, res[c]['line_s'], res[c].get('H'), res[c].get('frate', float('nan')))}")
    print("-" * 96)
    print("per-channel level: mean [cts]   noise RMS per pixel [cts]   (SNR above is RELATIVE to this floor)")
    for c in range(nch):
        print(f"  ch{c}: mean {res[c]['mean_level']:9.2f}   noise {res[c]['noise_rms']:8.2f}")
    # cross-channel ABSOLUTE probe: amplitude at the reference channel's top fixed peak bins
    ref = max(range(nch), key=lambda c: res[c]['peak_snr'])
    probe = [p for p in res[ref]['peaks'] if p['snr'] >= 20][:3]
    if probe:
        print(f"cross-channel ABSOLUTE amplitude at ch{ref}'s peak bins [cts] (same pickup on other ch?):")
        hdr = "  " + "".join(f"{'ch'+str(c):>10}" for c in range(nch))
        print(hdr)
        for i, p in enumerate(probe):
            py, px = p['bin']
            row = f"  #{i+1} (fx {p['fx_hz']/1e3:.2f} kHz):"
            vals = []
            for c in range(nch):
                Pc = res[c]['P']; Hc, Wc = Pc.shape
                vals.append(2.0*math.sqrt(Pc[py, px])/(Hc*Wc))
            print(f"{row:<28}" + "".join(f"{v:10.2f}" for v in vals))
    print("-" * 96)
    print("frame-mean temporal spectrum (drives CMI; mains alias at |50-n*fr|):")
    for c in range(nch):
        tm = res[c].get("tmean") or {}
        if tm:
            al = " ".join(f"{f}->{a:.2f}" for f, a in tm["alias"].items())
            hit = "  ** MAINS ALIAS MATCH: " + ", ".join(tm["match"]) if tm["match"] else ""
            print(f"  ch{c}: peak {tm['f_hz']:6.3f} Hz  SNR {tm['snr']:7.1f}   (alias {al}){hit}")
    print("-" * 96)
    M = np.stack([res[c]["frame_mean"] for c in range(nch)])
    t = np.arange(M.shape[1])
    M = np.stack([m - np.polyval(np.polyfit(t, m, 1), t) for m in M])   # linear detrend
    C = np.corrcoef(M)
    print("frame-mean cross-correlation, DETRENDED (common-source test; ~0 = independent):")
    for c in range(nch):
        print("   " + " ".join(f"{C[c, j]:6.2f}" for j in range(nch)))
    beats = {c: res[c]["f_beat_hz"] for c in range(nch)
             if res[c]["label"] == "STRIPE" and res[c]["f_beat_hz"] > 100}
    if len(beats) >= 2:
        cs = sorted(beats)
        print("along-line beat ratios (2.0 => 2f feedthrough on the higher one):")
        for i in cs:
            for j in cs:
                if j > i:
                    print(f"   ch{j}/ch{i} = {beats[j]/beats[i]:.2f}")
    print("=" * 96)


def probe_freq(res, frames, nch, f_hz, dwell_s, frate=float("nan")):
    """Candidates near along-line frequency f (kx = f*dwell, +-1 bin, any ky), with crawl.
    Scan-locked (fixed) candidates are listed but NOT counted as PRESENT: an asynchronous
    source (laser/EOM/shutter beat) must crawl unless it happens to be frame-commensurate."""
    print(f"PROBE {f_hz:.1f} Hz  (kx = {f_hz*dwell_s:.5f} c/px, bin {f_hz*dwell_s*res[0]['P'].shape[1]:.2f})")
    for c in range(nch):
        P = res[c]["P"]; H, W = P.shape
        cy, cx = H // 2, W // 2
        kb = f_hz * dwell_s * W
        X = frames[c]
        m = X.reshape(X.shape[0], -1).mean(axis=1); mbar = m.mean()
        Xn = X*(mbar/m)[:, None, None] if (mbar > 0 and m.min() > 0.2*mbar) else X
        R = Xn - Xn.mean(axis=0, keepdims=True)
        F = np.fft.fftshift(np.fft.fft2(R, axes=(1, 2)), axes=(1, 2))
        floor = 2.0*res[c]["noise_rms"]/math.sqrt(H*W)
        cands = []
        for sgn in (+1, -1):
            for d in (-1, 0, 1):
                px = int(round(cx + sgn*kb)) + d
                if not (0 <= px < W) or px == cx:
                    continue
                col = P[:, px]
                for py in np.argsort(col)[::-1][:4]:
                    amp = 2.0*math.sqrt(P[py, px])/(H*W)
                    if amp < 2*floor:
                        continue
                    coef = F[:, py, px]
                    crawl = abs(float(np.median(np.angle(coef[1:]*np.conj(coef[:-1])))))/(2*math.pi) \
                            if np.all(np.abs(coef) > 0) else float("nan")
                    cands.append((amp, (px-cx)/W, (py-cy)/H, crawl))
        cands.sort(reverse=True)
        present = [k for k in cands if k[0] > 3*floor and math.isfinite(k[3]) and k[3] > 0.02]
        tag = "   <-- PRESENT (crawling)" if present else ""
        print(f"  ch{c}: white floor ~{floor:5.2f} cts{tag}")
        for amp, kx, ky, crawl in cands[:5]:
            kind = "fixed/scan-locked" if crawl < 0.01 else "CRAWL"
            print(f"       amp {amp:7.2f}  kx {kx:+.4f} ky {ky:+.4f}  crawl {crawl:.3f}  {kind}")
        if math.isfinite(frate) and frate > 0:
            print(f"       (if this tone is scan-independent, expected crawl here = frac(f/frame) = "
                  f"{(f_hz/frate) % 1.0:.3f} or {1-((f_hz/frate) % 1.0):.3f})")


# ----------------------------------------------------------------- loading
def load_tif(path, nch, max_frames):
    import tifffile
    with tifffile.TiffFile(path) as tf:
        n = len(tf.pages)
        n = min(n, max_frames * nch) if max_frames else n
        pages = tf.asarray(key=range(n)).astype(np.float64)
        dwell = line = None
        frate = float("nan")
        try:
            fd = (tf.scanimage_metadata or {}).get("FrameData", {})
            frate = float(fd.get("SI.hRoiManager.scanFrameRate", np.nan))
            dwell = float(fd.get("SI.hScan2D.scanPixelTimeMean", np.nan))
            line = float(fd.get("SI.hRoiManager.linePeriod", np.nan))
            if not math.isfinite(dwell):
                ppl = float(fd.get("SI.hRoiManager.pixelsPerLine", np.nan))
                ff = float(fd.get("SI.hScan2D.fillFractionTemporal", 1.0))
                dwell = line * ff / ppl
        except Exception:
            pass
    frames = [pages[c::nch] for c in range(nch)]
    return frames, dwell, line, frate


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
    frate = 1.0 / (H * line)
    res = {c: analyze_channel(frames[c], dwell, line, frate) for c in range(4)}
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
    ap.add_argument("--probe-hz", type=float, default=None,
                    help="report amplitude/crawl at along-line freq f [Hz] (kx=f*dwell), any ky, per channel")
    ap.add_argument("--selftest", action="store_true")
    a = ap.parse_args()
    if a.selftest:
        sys.exit(selftest())
    if not a.tif:
        ap.error("tif required (or --selftest)")
    frames, dwell, line, frate = load_tif(a.tif, a.nch, a.max_frames)
    if a.dwell_us:
        dwell = a.dwell_us * 1e-6
    if a.line_us:
        line = a.line_us * 1e-6
    print(f"file {a.tif}\nframes/ch {frames[0].shape[0]}  shape {frames[0].shape[1:]}  "
          f"dwell {dwell*1e6 if dwell else float('nan'):.3f} us  line {line*1e6 if line else float('nan'):.1f} us  "
          f"frame {frate:.3f} Hz")
    if math.isfinite(frate) and frate > 0:
        for fm in (50.0, 100.0):
            cyc = fm / frate
            lock = "  <- integer: mains would appear FRAME-LOCKED (crawl~0)" if abs(cyc - round(cyc)) < 0.03 else ""
            print(f"  mains {int(fm):>3} Hz = {cyc:.3f} cycles/frame{lock}")
    res = {c: analyze_channel(frames[c], dwell, line, frate) for c in range(a.nch)}
    report(res, a.nch)
    if a.probe_hz and dwell:
        probe_freq(res, frames, a.nch, a.probe_hz, dwell, frate)


if __name__ == "__main__":
    main()
