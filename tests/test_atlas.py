"""Synthetic tests and fxc ps_3_0 verification for native/atlas.hlsl."""

import re
import subprocess
import tempfile
import unittest
from pathlib import Path

try:
    import numpy as np
except ImportError:
    raise unittest.SkipTest("Install numpy to run the numerical shader tests") from None

from shader_tools import FXC

ROOT = Path(__file__).resolve().parents[1]
SHADER = ROOT / "native" / "atlas.hlsl"


def _sample_bilinear(img, u, v, address="wrap"):
    h, w = img.shape[:2]
    x = u * w - 0.5
    y = v * h - 0.5
    x0 = np.floor(x).astype(np.int32)
    y0 = np.floor(y).astype(np.int32)
    fx = (x - x0)[..., None]
    fy = (y - y0)[..., None]
    if address == "clamp":
        x0i, x1i = np.clip(x0, 0, w - 1), np.clip(x0 + 1, 0, w - 1)
        y0i, y1i = np.clip(y0, 0, h - 1), np.clip(y0 + 1, 0, h - 1)
    else:
        x0i, x1i = x0 % w, (x0 + 1) % w
        y0i, y1i = y0 % h, (y0 + 1) % h
    t00 = img[y0i, x0i]
    t10 = img[y0i, x1i]
    t01 = img[y1i, x0i]
    t11 = img[y1i, x1i]
    return (t00 * (1.0 - fx) + t10 * fx) * (1.0 - fy) + (t01 * (1.0 - fx) + t11 * fx) * fy


def _ewa_w(ox, oy, tsx, tsy, nsx, nsy):
    dt = ox * tsx + oy * tsy
    dn = ox * nsx + oy * nsy
    u = np.minimum(dt * dt + dn * dn, 4.0)
    win = 1.0 - 0.25 * u
    q = 0.45 * u - 1.0
    return (q * q - 0.3025) * (win * win)


def eval_atlas_shader(img, u, v, c0, address="wrap"):
    """Exact NumPy mirror of native/atlas.hlsl."""
    u = np.asarray(u, dtype=np.float64)
    v = np.asarray(v, dtype=np.float64)
    strength = float(np.clip(c0[2], 0.0, 1.5))
    strength01 = float(np.clip(strength, 0.0, 1.0))

    if strength01 <= 0.001:
        return np.clip(_sample_bilinear(img, u, v, address), 0.0, 1.0)

    inv_x = max(float(c0[0]), 1e-6)
    inv_y = max(float(c0[1]), 1e-6)
    tx_sz, ty_sz = 1.0 / inv_x, 1.0 / inv_y

    px, py = u * tx_sz - 0.5, v * ty_sz - 0.5
    ix, iy = np.floor(px), np.floor(py)
    fx, fy = px - ix, py - iy
    omfx, omfy = 1.0 - fx, 1.0 - fy

    u0, u1, u2, u3 = (ix - 0.5) * inv_x, (ix + 0.5) * inv_x, (ix + 1.5) * inv_x, (ix + 2.5) * inv_x
    v0, v1, v2, v3 = (iy - 0.5) * inv_y, (iy + 0.5) * inv_y, (iy + 1.5) * inv_y, (iy + 2.5) * inv_y

    r11 = _sample_bilinear(img, u1, v1, address)
    r12 = _sample_bilinear(img, u2, v1, address)
    r21 = _sample_bilinear(img, u1, v2, address)
    r22 = _sample_bilinear(img, u2, v2, address)

    b00, b10, b01, b11 = omfx * omfy, fx * omfy, omfx * fy, fx * fy
    lin_raw_rgb = (
        b00[..., None] * r11[..., :3]
        + b10[..., None] * r12[..., :3]
        + b01[..., None] * r21[..., :3]
        + b11[..., None] * r22[..., :3]
    )

    aw0, aw1, aw2, aw3 = b00 * r11[..., 3], b10 * r12[..., 3], b01 * r21[..., 3], b11 * r22[..., 3]
    a_sum = aw0 + aw1 + aw2 + aw3
    has_a = (a_sum > 1e-4)[..., None]
    alpha_bias = np.where(has_a, 0.0, 1.0)
    fill_rgb = np.where(
        has_a,
        (
            aw0[..., None] * r11[..., :3]
            + aw1[..., None] * r12[..., :3]
            + aw2[..., None] * r21[..., :3]
            + aw3[..., None] * r22[..., :3]
        )
        / np.maximum(a_sum[..., None], 1e-4),
        lin_raw_rgb,
    )

    def clean(t):
        av = np.clip(t[..., 3:4] * 8.0 + alpha_bias, 0.0, 1.0)
        return np.concatenate([fill_rgb + av * (t[..., :3] - fill_rgb), t[..., 3:4]], axis=-1)

    t11, t12, t21, t22 = clean(r11), clean(r12), clean(r21), clean(r22)
    t01 = clean(_sample_bilinear(img, u1, v0, address))
    t02 = clean(_sample_bilinear(img, u2, v0, address))
    t10 = clean(_sample_bilinear(img, u0, v1, address))
    t13 = clean(_sample_bilinear(img, u3, v1, address))
    t20 = clean(_sample_bilinear(img, u0, v2, address))
    t23 = clean(_sample_bilinear(img, u3, v2, address))
    t31 = clean(_sample_bilinear(img, u1, v3, address))
    t32 = clean(_sample_bilinear(img, u2, v3, address))

    def sig(t):
        return 0.299 * t[..., 0] + 0.587 * t[..., 1] + 0.114 * t[..., 2] + 0.50 * t[..., 3]

    s01, s02 = sig(t01), sig(t02)
    s10, s11, s12, s13 = sig(t10), sig(t11), sig(t12), sig(t13)
    s20, s21, s22, s23 = sig(t20), sig(t21), sig(t22), sig(t23)
    s31, s32 = sig(t31), sig(t32)

    gx0, gx1, gx2, gx3 = 0.5 * (s12 - s10), 0.5 * (s13 - s11), 0.5 * (s22 - s20), 0.5 * (s23 - s21)
    gy0, gy1, gy2, gy3 = 0.5 * (s21 - s01), 0.5 * (s22 - s02), 0.5 * (s31 - s11), 0.5 * (s32 - s12)

    jxx = b00 * gx0 * gx0 + b10 * gx1 * gx1 + b01 * gx2 * gx2 + b11 * gx3 * gx3
    jyy = b00 * gy0 * gy0 + b10 * gy1 * gy1 + b01 * gy2 * gy2 + b11 * gy3 * gy3
    jxy = b00 * gx0 * gy0 + b10 * gx1 * gy1 + b01 * gx2 * gy2 + b11 * gx3 * gy3

    trace = jxx + jyy
    diff = jxx - jyy
    disc = np.sqrt(diff * diff + 4.0 * jxy * jxy + 1e-12)
    lam1 = 0.5 * (trace + disc)
    lam2 = np.maximum(0.0, 0.5 * (trace - disc))

    mgx = b00 * gx0 + b10 * gx1 + b01 * gx2 + b11 * gx3
    mgy = b00 * gy0 + b10 * gy1 + b01 * gy2 + b11 * gy3
    grad_var = np.maximum(0.0, trace - (mgx * mgx + mgy * mgy))
    aniso = (lam1 - lam2) / (lam1 + lam2 + 1e-4)
    edge_gate = (lam1 / (lam1 + 0.008)) * (grad_var / (grad_var + 0.0025))
    coherence = aniso * edge_gate

    nx = np.where(jxx >= jyy, lam1 - jyy, jxy)
    ny = np.where(jxx >= jyy, jxy, lam1 - jxx)
    inv_n = 1.0 / np.sqrt(np.maximum(nx * nx + ny * ny, 1e-12))
    nx, ny = nx * inv_n, ny * inv_n
    tx, ty = -ny, nx

    tsx, tsy = tx / (1.0 + 0.60 * coherence), ty / (1.0 + 0.60 * coherence)
    nsx, nsy = nx / (1.0 - 0.18 * coherence), ny / (1.0 - 0.18 * coherence)

    oxm, ox0, ox1, ox2 = -1.0 - fx, -fx, 1.0 - fx, 2.0 - fx
    oym, oy0, oy1, oy2 = -1.0 - fy, -fy, 1.0 - fy, 2.0 - fy

    ew01, ew02 = _ewa_w(ox0, oym, tsx, tsy, nsx, nsy), _ewa_w(ox1, oym, tsx, tsy, nsx, nsy)
    ew10, ew11 = _ewa_w(oxm, oy0, tsx, tsy, nsx, nsy), _ewa_w(ox0, oy0, tsx, tsy, nsx, nsy)
    ew12, ew13 = _ewa_w(ox1, oy0, tsx, tsy, nsx, nsy), _ewa_w(ox2, oy0, tsx, tsy, nsx, nsy)
    ew20, ew21 = _ewa_w(oxm, oy1, tsx, tsy, nsx, nsy), _ewa_w(ox0, oy1, tsx, tsy, nsx, nsy)
    ew22, ew23 = _ewa_w(ox1, oy1, tsx, tsy, nsx, nsy), _ewa_w(ox2, oy1, tsx, tsy, nsx, nsy)
    ew31, ew32 = _ewa_w(ox0, oy2, tsx, tsy, nsx, nsy), _ewa_w(ox1, oy2, tsx, tsy, nsx, nsy)
    inv_ewa = 1.0 / np.maximum(
        ew01 + ew02 + ew10 + ew11 + ew12 + ew13 + ew20 + ew21 + ew22 + ew23 + ew31 + ew32, 1e-4
    )

    fx2, fx3 = fx * fx, fx * fx * fx
    fy2, fy3 = fy * fy, fy * fy * fy
    wx = (
        -0.5 * fx + fx2 - 0.5 * fx3,
        1.0 - 2.5 * fx2 + 1.5 * fx3,
        0.5 * fx + 2.0 * fx2 - 1.5 * fx3,
        -0.5 * fx2 + 0.5 * fx3,
    )
    wy = (
        -0.5 * fy + fy2 - 0.5 * fy3,
        1.0 - 2.5 * fy2 + 1.5 * fy3,
        0.5 * fy + 2.0 * fy2 - 1.5 * fy3,
        -0.5 * fy2 + 0.5 * fy3,
    )
    inv_cr = 1.0 / (1.0 - (wx[0] + wx[3]) * (wy[0] + wy[3]))
    eb = np.clip(coherence * 1.15, 0.0, 1.0)

    def blend_w(w_cr, w_ew):
        return (w_cr + eb * (w_ew * inv_ewa - w_cr))[..., None]

    recon = (
        blend_w(wy[0] * inv_cr * wx[1], ew01) * t01
        + blend_w(wy[0] * inv_cr * wx[2], ew02) * t02
        + blend_w(wy[1] * inv_cr * wx[0], ew10) * t10
        + blend_w(wy[1] * inv_cr * wx[1], ew11) * t11
        + blend_w(wy[1] * inv_cr * wx[2], ew12) * t12
        + blend_w(wy[1] * inv_cr * wx[3], ew13) * t13
        + blend_w(wy[2] * inv_cr * wx[0], ew20) * t20
        + blend_w(wy[2] * inv_cr * wx[1], ew21) * t21
        + blend_w(wy[2] * inv_cr * wx[2], ew22) * t22
        + blend_w(wy[2] * inv_cr * wx[3], ew23) * t23
        + blend_w(wy[3] * inv_cr * wx[1], ew31) * t31
        + blend_w(wy[3] * inv_cr * wx[2], ew32) * t32
    )

    lo4 = np.minimum(np.minimum(t11, t12), np.minimum(t21, t22))
    hi4 = np.maximum(np.maximum(t11, t12), np.maximum(t21, t22))
    lin_clean = (
        b00[..., None] * t11 + b10[..., None] * t12 + b01[..., None] * t21 + b11[..., None] * t22
    )
    recon = np.clip(recon, lo4, hi4)

    base = np.concatenate(
        [lin_raw_rgb + strength01 * (lin_clean[..., :3] - lin_raw_rgb), lin_clean[..., 3:4]],
        axis=-1,
    )
    out = base + strength * (recon - lin_clean)
    return np.clip(out, np.minimum(lo4, base), np.maximum(hi4, base)).clip(0.0, 1.0)


def _build_mips(img):
    mips = [img.astype(np.float64)]
    cur = mips[0]
    while cur.shape[0] > 1 or cur.shape[1] > 1:
        cur = 0.25 * (cur[0::2, 0::2] + cur[0::2, 1::2] + cur[1::2, 0::2] + cur[1::2, 1::2])
        mips.append(cur)
    return mips


def _sample_aniso16(mips, u, v, dux, dvx, duy, dvy):
    h, w = mips[0].shape[:2]
    gxx, gxy = dux * w, dvx * h
    gyx, gyy = duy * w, dvy * h
    a = gxx * gxx + gxy * gxy
    c = gyx * gyx + gyy * gyy
    b = gxx * gyx + gxy * gyy
    disc = np.sqrt(np.maximum(0.0, (a - c) ** 2 + 4.0 * b * b))
    rho_max = np.sqrt(np.maximum(1e-12, 0.5 * (a + c + disc)))
    rho_min = np.sqrt(np.maximum(1e-12, 0.5 * (a + c - disc)))
    ratio = np.clip(rho_max / rho_min, 1.0, 16.0)
    lod = np.clip(np.log2(np.maximum(rho_min, rho_max / 16.0)), 0.0, len(mips) - 1.0)
    vx = np.where(a >= c, 0.5 * (a + c + disc) - c, b)
    vy = np.where(a >= c, b, 0.5 * (a + c + disc) - a)
    inv_v = 1.0 / np.sqrt(np.maximum(1e-12, vx * vx + vy * vy))
    maj_u = (vx * inv_v) * dux + (vy * inv_v) * duy
    maj_v = (vx * inv_v) * dvx + (vy * inv_v) * dvy
    ntaps = np.clip(np.ceil(ratio).astype(np.int32), 1, 16)
    out = np.zeros(u.shape + (4,), dtype=np.float64)
    l0 = np.floor(lod).astype(np.int32)
    l1 = np.minimum(l0 + 1, len(mips) - 1)
    lf = (lod - l0)[..., None]
    for n in np.unique(ntaps):
        mask = ntaps == n
        acc = np.zeros((int(np.sum(mask)), 4), dtype=np.float64)
        for k in range(n):
            t = (k + 0.5) / n - 0.5
            uk, vk = u[mask] + t * maj_u[mask], v[mask] + t * maj_v[mask]
            for lvl in np.unique(np.concatenate([l0[mask], l1[mask]])):
                m0 = l0[mask] == lvl
                if np.any(m0):
                    acc[m0] += (1.0 - lf[mask][m0]) * _sample_bilinear(mips[lvl], uk[m0], vk[m0])
                m1 = l1[mask] == lvl
                if np.any(m1):
                    acc[m1] += lf[mask][m1] * _sample_bilinear(mips[lvl], uk[m1], vk[m1])
        out[mask] = acc / n
    return out


class AtlasShaderCompile(unittest.TestCase):
    def test_fxc_ps30_contract(self):
        self.assertTrue(SHADER.is_file(), f"missing {SHADER}")
        if FXC is None:
            self.skipTest("Set SKY3_FXC to run the Windows SDK compile check")
        self.assertTrue(FXC.is_file(), f"missing fxc.exe at {FXC}")
        with tempfile.TemporaryDirectory() as tmp:
            asm_path = Path(tmp) / "atlas.asm"
            pso_path = Path(tmp) / "atlas.pso"
            res = subprocess.run(
                [
                    str(FXC),
                    "/nologo",
                    "/T",
                    "ps_3_0",
                    "/E",
                    "main",
                    "/O3",
                    "/WX",
                    "/Fc",
                    str(asm_path),
                    "/Fo",
                    str(pso_path),
                    str(SHADER),
                ],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(res.returncode, 0, res.stderr + res.stdout)
            self.assertGreater(pso_path.stat().st_size, 0)
            asm = asm_path.read_text(encoding="utf-8", errors="replace")

        self.assertIn("    ps_3_0", asm)
        reg_rows = re.findall(r"^//\s+(\w+)\s+(c\d+|s\d+)\s+(\d+)\s*$", asm, re.MULTILINE)
        self.assertEqual(sorted(reg_rows), [("c0", "c0", "1"), ("s0", "s0", "1")])
        self.assertIn("dcl_texcoord v0.xy", asm)
        self.assertIn("dcl_2d s0", asm)
        self.assertNotIn("dcl_color", asm)
        self.assertNotIn("dsx ", asm)
        self.assertNotIn("dsy ", asm)
        self.assertIn("oC0", asm)
        self.assertIn("if_ge ", asm)
        # 1 tap in strength==0 fast path + 12 taps in active path = 13 static texldl.
        self.assertEqual(len(re.findall(r"\btexldl\b", asm)), 13)

        slots_match = re.search(r"approximately (\d+) instruction slots used", asm)
        self.assertIsNotNone(slots_match)
        self.assertLess(int(slots_match.group(1)), 350)
        regs = [int(m) for m in re.findall(r"\br(\d+)\b", asm)]
        self.assertLess(max(regs), 30)


class AtlasShaderBehavior(unittest.TestCase):
    def test_disabled_fallback_and_weight_positivity(self):
        rng = np.random.default_rng(3)
        tex = rng.uniform(0.05, 0.95, (32, 32, 4))
        ey, ex = np.mgrid[0:64, 0:64]
        eu, ev = (ex + 0.5) / 64.0, (ey + 0.5) / 64.0
        out = eval_atlas_shader(tex, eu, ev, c0=(1 / 32, 1 / 32, 0.0, 0.0))
        expected = _sample_bilinear(tex, eu, ev)
        self.assertLess(float(np.max(np.abs(out - expected))), 1e-6)

        # Verify 12-tap EWA weight sum stays strictly positive for all sub-texel phases & angles.
        fs = np.linspace(0.0, 1.0, 9)
        fx, fy = np.meshgrid(fs, fs)
        fx, fy = fx.ravel(), fy.ravel()
        min_sum = 1e9
        for coh in (0.0, 0.5, 1.0):
            ist, isn = 1.0 / (1.0 + 0.60 * coh), 1.0 / (1.0 - 0.18 * coh)
            for deg in range(0, 180, 10):
                ang = np.deg2rad(deg)
                nx, ny = np.cos(ang), np.sin(ang)
                tsx, tsy, nsx, nsy = -ny * ist, nx * ist, nx * isn, ny * isn
                wsum = np.zeros_like(fx)
                for dy in (-1, 0, 1, 2):
                    for dx in (-1, 0, 1, 2):
                        if dy in (-1, 2) and dx in (-1, 2):
                            continue
                        wsum += _ewa_w(dx - fx, dy - fy, tsx, tsy, nsx, nsy)
                min_sum = min(min_sum, float(wsum.min()))
        self.assertGreater(min_sum, 0.40)

    def test_zero_halo_and_linear_gradient(self):
        # 2-texel narrow shelf: 0.0 -> 0.4, 0.4 -> 1.0
        stair = np.zeros((16, 16, 4))
        stair[..., 3] = 1.0
        stair[:, 6:8, :3] = 0.4
        stair[:, 8:14, :3] = 1.0
        xs = np.linspace(6.5, 7.5, 33) / 16.0
        ys = np.full_like(xs, 8.5 / 16.0)
        for s in (1.0, 1.5):
            out = eval_atlas_shader(stair, xs, ys, c0=(1 / 16, 1 / 16, s, 0.0))
            self.assertAlmostEqual(float(out[..., :3].min()), 0.4, places=6)
            self.assertAlmostEqual(float(out[..., :3].max()), 0.4, places=6)

        # 2-texel bright bar: 0.2 -> 0.7 -> 0.2
        bar = np.full((16, 16, 4), 0.2)
        bar[..., 3] = 1.0
        bar[:, 7:9, :3] = 0.7
        xs2 = np.linspace(4.0, 12.0, 129) / 16.0
        ys2 = np.full_like(xs2, 8.5 / 16.0)
        for s in (1.0, 1.5):
            out = eval_atlas_shader(bar, xs2, ys2, c0=(1 / 16, 1 / 16, s, 0.0))
            self.assertGreaterEqual(float(out[..., :3].min()), 0.2 - 1e-7)
            self.assertLessEqual(float(out[..., :3].max()), 0.7 + 1e-7)

        # Tilted linear RGB gradient stays exact (< 2e-4)
        yy, xx = np.mgrid[0:32, 0:32]
        grad = np.ones((32, 32, 4))
        grad[..., 0] = (xx * 0.6 + yy * 0.4) / 32.0
        grad[..., 1] = (xx * 0.2 + yy * 0.7) / 32.0
        grad[..., 2] = (xx * 0.5 + yy * 0.3) / 32.0
        ey, ex = np.mgrid[4 * 2 : 28 * 2, 4 * 2 : 28 * 2]
        eu, ev = (ex + 0.5) / 64.0, (ey + 0.5) / 64.0
        gt = np.stack(
            [
                ((eu * 32 - 0.5) * 0.6 + (ev * 32 - 0.5) * 0.4) / 32.0,
                ((eu * 32 - 0.5) * 0.2 + (ev * 32 - 0.5) * 0.7) / 32.0,
                ((eu * 32 - 0.5) * 0.5 + (ev * 32 - 0.5) * 0.3) / 32.0,
            ],
            axis=-1,
        )
        out_g = eval_atlas_shader(grad, eu, ev, c0=(1 / 32, 1 / 32, 1.0, 0.0))
        self.assertLess(float(np.max(np.abs(out_g[..., :3] - gt))), 2e-4)

    def test_2x_detail_clarity_and_mip1_consistency(self):
        sub, n = 8, 32
        sy, sx = np.mgrid[0 : n * sub, 0 : n * sub] / float(sub)
        ey, ex = np.mgrid[4 * 2 : (n - 4) * 2, 4 * 2 : (n - 4) * 2]
        eu, ev = (ex + 0.5) / (2.0 * n), (ey + 0.5) / (2.0 * n)

        cases = [
            (
                np.clip(
                    0.5
                    + ((sx - 16) * np.sin(np.deg2rad(27)) - (sy - 16) * np.cos(np.deg2rad(27)))
                    * 2.5,
                    0,
                    1,
                ),
                5.5,
                1e-3,
            ),
            (
                np.clip(
                    0.5
                    + ((sx - 16) * np.sin(np.deg2rad(45)) - (sy - 16) * np.cos(np.deg2rad(45)))
                    * 2.5,
                    0,
                    1,
                ),
                5.5,
                1e-3,
            ),
            (np.clip(1.0 - np.abs(np.hypot(sx - 16, sy - 16) - 8.5) * 1.6, 0, 1), 3.0, 5e-3),
        ]
        for gt_hi, min_gain_db, max_mean_diff in cases:
            tex = np.ones((n, n, 4))
            tex[..., :3] = gt_hi.reshape(n, sub, n, sub).mean(axis=(1, 3))[..., None]
            gt_2x = gt_hi.reshape(2 * n, sub // 2, 2 * n, sub // 2).mean(axis=(1, 3))[
                4 * 2 : (n - 4) * 2, 4 * 2 : (n - 4) * 2
            ]
            out_b = _sample_bilinear(tex, eu, ev)[..., 0]
            out_a = eval_atlas_shader(tex, eu, ev, c0=(1 / n, 1 / n, 1.0, 0.0))[..., 0]
            psnr_b = -20.0 * np.log10(np.sqrt(np.mean((out_b - gt_2x) ** 2)))
            psnr_a = -20.0 * np.log10(np.sqrt(np.mean((out_a - gt_2x) ** 2)))
            self.assertGreater(psnr_a - psnr_b, min_gain_db)
            self.assertLess(abs(float(out_a.mean() - out_b.mean())), max_mean_diff)

            # Mip-1 round-trip closer to original 1x texture than bilinear.
            mip1_b = 0.25 * (
                out_b[0::2, 0::2] + out_b[0::2, 1::2] + out_b[1::2, 0::2] + out_b[1::2, 1::2]
            )
            mip1_a = 0.25 * (
                out_a[0::2, 0::2] + out_a[0::2, 1::2] + out_a[1::2, 0::2] + out_a[1::2, 1::2]
            )
            orig = tex[4 : n - 4, 4 : n - 4, 0]
            self.assertLess(
                float(np.sqrt(np.mean((mip1_a - orig) ** 2))),
                float(np.sqrt(np.mean((mip1_b - orig) ** 2))) * 0.65,
            )

    def test_alpha_skeleton_and_transparent_edges(self):
        ry, rx = np.mgrid[0:32, 0:32]
        ru, rv = (rx + 0.5) / 32.0, (ry + 0.5) / 32.0

        # 1-texel straight vertical & 45-deg diagonal alpha railing bar
        rail = np.zeros((16, 16, 4))
        rail[:, 8] = [0.25, 0.28, 0.32, 1.0]
        for k in range(16):
            rail[k, (k + 2) % 16] = [0.25, 0.28, 0.32, 1.0]
        rt_rail = eval_atlas_shader(rail, ru, rv, c0=(1 / 16, 1 / 16, 1.0, 0.0))
        self.assertGreater(float(rt_rail[4, 16, 3]), 0.85)
        self.assertGreater(float(rt_rail[4, 17, 3]), 0.85)
        self.assertLess(float(rt_rail[4, 15, 3]), 0.15)
        diag_a = [rt_rail[2 * k, (2 * k + 4) % 32, 3] for k in range(3, 10)] + [
            rt_rail[2 * k + 1, (2 * k + 5) % 32, 3] for k in range(3, 10)
        ]
        self.assertGreater(min(diag_a), 0.70)
        self.assertLess(float(np.max(np.abs(rt_rail[4, 15:19, :3] - [0.25, 0.28, 0.32]))), 1e-5)

        # Shaded leaf against black and magenta transparent backgrounds (identical clean edges)
        outs = []
        for bg in ([0.0, 0.0, 0.0, 0.0], [1.0, 0.0, 1.0, 0.0]):
            leaf = np.zeros((16, 16, 4))
            leaf[:, :] = bg
            for x in range(2, 9):
                leaf[:, x] = [0.18, 0.35 + 0.04 * (x - 2), 0.14, 1.0]
            outs.append(eval_atlas_shader(leaf, ru, rv, c0=(1 / 16, 1 / 16, 1.0, 0.0)))
        self.assertLess(float(np.max(np.abs(outs[0][16, 16:19] - outs[1][16, 16:19]))), 1e-5)
        self.assertAlmostEqual(float(outs[0][16, 18, 1]), 0.59, places=2)

        # Two-color semi-transparent stained glass: unbiased midpoint symmetry
        glass = np.zeros((16, 16, 4))
        glass[:, :8] = [0.9, 0.1, 0.1, 0.6]
        glass[:, 8:] = [0.1, 0.2, 0.9, 0.3]
        rt_glass = eval_atlas_shader(glass, ru, rv, c0=(1 / 16, 1 / 16, 1.0, 0.0))
        self.assertAlmostEqual(float(rt_glass[16, 15, 0] + rt_glass[16, 16, 0]), 1.0, places=2)
        self.assertAlmostEqual(float(rt_glass[16, 15, 3] + rt_glass[16, 16, 3]), 0.9, places=2)

        # All-zero-alpha 0x00RRGGBB opaque texture never turns black
        zero_a = np.zeros((16, 16, 4))
        zero_a[:, :8, :3] = [0.8, 0.5, 0.2]
        zero_a[:, 8:, :3] = [0.2, 0.4, 0.7]
        rt_za = eval_atlas_shader(zero_a, ru, rv, c0=(1 / 16, 1 / 16, 1.0, 0.0))
        self.assertLess(float(np.max(np.abs(rt_za[16, 10, :3] - [0.8, 0.5, 0.2]))), 1e-5)
        self.assertAlmostEqual(float(rt_za[..., 3].max()), 0.0, places=6)

    def test_3d_oblique_shimmer_safety_and_edge_cases(self):
        h = w = 64
        ty, tx = np.mgrid[0:h, 0:w]
        stone = np.ones((h, w, 4))
        p = np.full((h, w), 0.60)
        p[(ty % 8) == 0] = 0.16
        p[(ty % 8) == 1] = 0.80
        p[((tx + 4 * (ty // 8)) % 12) == 0] = 0.18
        stone[..., :3] = p[..., None]

        ey, ex = np.mgrid[0 : 2 * h, 0 : 2 * w]
        rt2x = eval_atlas_shader(
            stone, (ex + 0.5) / (2.0 * w), (ey + 0.5) / (2.0 * h), c0=(1 / w, 1 / h, 1.0, 0.0)
        )
        mips_1x, mips_2x = _build_mips(stone), _build_mips(rt2x)

        ang = np.deg2rad(31.0)
        ca, sa = np.cos(ang), np.sin(ang)
        py_s, px_s = np.mgrid[0:16, 0:24].astype(np.float64)
        dux, dvx = np.full_like(px_s, (0.85 * ca) / w), np.full_like(px_s, (0.85 * sa) / h)
        duy, dvy = np.full_like(px_s, (-2.8 * sa) / w), np.full_like(px_s, (2.8 * ca) / h)

        seq_1x, seq_2x = [], []
        for s in range(8):
            sh = s * 0.125
            u = px_s * dux + (py_s + sh) * duy
            v = px_s * dvx + (py_s + sh) * dvy
            seq_1x.append(_sample_aniso16(mips_1x, u, v, dux, dvx, duy, dvy)[..., 0])
            seq_2x.append(_sample_aniso16(mips_2x, u, v, dux, dvx, duy, dvy)[..., 0])
        shimmer_1x = float(np.mean(np.std(np.stack(seq_1x, axis=0), axis=0)))
        shimmer_2x = float(np.mean(np.std(np.stack(seq_2x, axis=0), axis=0)))
        self.assertLessEqual(shimmer_2x, shimmer_1x * 1.04)

        # Non-square + clamp + degenerate c0 safety
        rng = np.random.default_rng(11)
        ns = rng.uniform(0.0, 1.0, (128, 256, 4))
        u_d = np.array([-0.1, 0.0, 0.5, 1.0, 1.2])
        v_d = np.array([1.1, 0.0, 0.5, 1.0, -0.2])
        for c0 in (
            (1 / 256, 1 / 128, 1.0, 0.0),
            (1 / 256, 1 / 128, -1.0, 0.0),
            (0.0, 0.0, 9.0, 0.0),
        ):
            out = eval_atlas_shader(ns, u_d, v_d, c0=c0, address="clamp")
            self.assertTrue(np.all(np.isfinite(out)))
            self.assertGreaterEqual(float(out.min()), 0.0)
            self.assertLessEqual(float(out.max()), 1.0)


if __name__ == "__main__":
    unittest.main()
