"""Synthetic tests and fxc ps_3_0 verification for native/scene.hlsl."""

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
SHADER = ROOT / "native" / "scene.hlsl"


def _smoothstep(edge0, edge1, x):
    t = np.clip((x - edge0) / (edge1 - edge0), 0.0, 1.0)
    return t * t * (3.0 - 2.0 * t)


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


def _build_mips(img):
    mips = [img.astype(np.float64)]
    cur = mips[0]
    while cur.shape[0] > 1 or cur.shape[1] > 1:
        h, w = cur.shape[:2]
        if h >= 2 and w >= 2:
            cur = 0.25 * (cur[0::2, 0::2] + cur[0::2, 1::2] + cur[1::2, 0::2] + cur[1::2, 1::2])
        elif h >= 2:
            cur = 0.5 * (cur[0::2, :] + cur[1::2, :])
        else:
            cur = 0.5 * (cur[:, 0::2] + cur[:, 1::2])
        mips.append(cur)
    return mips


def _sample_mip(mips, u, v, lod, trilinear=True, address="wrap"):
    max_lod = len(mips) - 1
    lod_c = np.clip(lod, 0.0, float(max_lod))
    out = np.zeros(u.shape + (4,), dtype=np.float64)
    if not trilinear:
        lvl_map = np.clip(np.round(lod_c).astype(np.int32), 0, max_lod)
        for lvl in np.unique(lvl_map):
            m = lvl_map == lvl
            out[m] = _sample_bilinear(mips[lvl], u[m], v[m], address)
        return out
    l0 = np.floor(lod_c).astype(np.int32)
    l1 = np.minimum(l0 + 1, max_lod)
    frac = (lod_c - l0)[..., None]
    for lvl in np.unique(np.concatenate([l0.ravel(), l1.ravel()])):
        m0 = l0 == lvl
        if np.any(m0):
            out[m0] += (1.0 - frac[m0]) * _sample_bilinear(mips[lvl], u[m0], v[m0], address)
        m1 = l1 == lvl
        if np.any(m1):
            out[m1] += frac[m1] * _sample_bilinear(mips[lvl], u[m1], v[m1], address)
    return out


def _sample_aniso16(mips, u, v, dux, dvx, duy, dvy, trilinear=True, address="wrap"):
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
    lod = np.log2(np.maximum(rho_min, rho_max / 16.0))
    vx = np.where(a >= c, 0.5 * (a + c + disc) - c, b)
    vy = np.where(a >= c, b, 0.5 * (a + c + disc) - a)
    vlen = np.sqrt(np.maximum(1e-12, vx * vx + vy * vy))
    sx, sy = vx / vlen, vy / vlen
    maj_u = sx * dux + sy * duy
    maj_v = sx * dvx + sy * dvy
    ntaps = np.clip(np.ceil(ratio).astype(np.int32), 1, 16)
    out = np.zeros(u.shape + (4,), dtype=np.float64)
    for n in np.unique(ntaps):
        mask = ntaps == n
        acc = np.zeros((int(np.sum(mask)), 4), dtype=np.float64)
        for k in range(n):
            t = (k + 0.5) / n - 0.5
            acc += _sample_mip(
                mips,
                u[mask] + t * maj_u[mask],
                v[mask] + t * maj_v[mask],
                lod[mask],
                trilinear=trilinear,
                address=address,
            )
        out[mask] = acc / n
    return out


def eval_scene_shader(
    mips,
    u,
    v,
    dux,
    dvx,
    duy,
    dvy,
    c0,
    diffuse=None,
    specular=None,
    trilinear=True,
    address="wrap",
):
    """Exact NumPy mirror of native/scene.hlsl."""
    u = np.asarray(u, dtype=np.float64)
    v = np.asarray(v, dtype=np.float64)
    dux = np.broadcast_to(np.asarray(dux, dtype=np.float64), u.shape)
    dvx = np.broadcast_to(np.asarray(dvx, dtype=np.float64), u.shape)
    duy = np.broadcast_to(np.asarray(duy, dtype=np.float64), u.shape)
    dvy = np.broadcast_to(np.asarray(dvy, dtype=np.float64), u.shape)

    inv_x = max(float(c0[0]), 1e-6)
    inv_y = max(float(c0[1]), 1e-6)
    strength = float(np.clip(c0[2], 0.0, 1.5))
    strength01 = float(np.clip(strength, 0.0, 1.0))
    has_spec = float(np.clip(c0[3], 0.0, 1.0))

    tex_color = np.zeros(u.shape + (4,), dtype=np.float64)
    if strength01 <= 0.001:
        tex_color = _sample_aniso16(mips, u, v, dux, dvx, duy, dvy, trilinear, address)
    else:
        tx_sz, ty_sz = 1.0 / inv_x, 1.0 / inv_y
        gxx, gxy = dux * tx_sz, dvx * ty_sz
        gyx, gyy = duy * tx_sz, dvy * ty_sz

        a = gxx * gxx + gxy * gxy
        c = gyx * gyx + gyy * gyy
        b = gxx * gyx + gxy * gyy
        trace = a + c
        diff = a - c
        disc = np.sqrt(diff * diff + 4.0 * b * b + 1e-12)
        rho_max_sq = 0.5 * (trace + disc)

        recon_mask = 1.0 - _smoothstep(0.18, 0.72, rho_max_sq)
        recon_w = strength01 * recon_mask
        mag = recon_w > 0.001

        if np.any(mag):
            um, vm = u[mag], v[mag]
            px, py = um * tx_sz - 0.5, vm * ty_sz - 0.5
            ix, iy = np.floor(px), np.floor(py)
            fx, fy = px - ix, py - iy
            omfx, omfy = 1.0 - fx, 1.0 - fy
            ffx, ffy = fx * omfx, fy * omfy

            w12x, w12y = 1.0 + 0.5 * ffx, 1.0 + 0.5 * ffy
            w0x, w0y = -0.5 * ffx * omfx, -0.5 * ffy * omfy
            w3x, w3y = -0.5 * ffx * fx, -0.5 * ffy * fy
            w2x = fx + 0.5 * ffx * (3.0 * fx - 1.0)
            w2y = fy + 0.5 * ffy * (3.0 * fy - 1.0)
            offx, offy = w2x / w12x, w2y / w12y

            u00, v00 = (ix + 0.5) * inv_x, (iy + 0.5) * inv_y
            u11, v11 = u00 + inv_x, v00 + inv_y
            t00 = _sample_bilinear(mips[0], u00, v00, address)
            t10 = _sample_bilinear(mips[0], u11, v00, address)
            t01 = _sample_bilinear(mips[0], u00, v11, address)
            t11 = _sample_bilinear(mips[0], u11, v11, address)

            lo4 = np.minimum(np.minimum(t00, t10), np.minimum(t01, t11))
            hi4 = np.maximum(np.maximum(t00, t10), np.maximum(t01, t11))
            fx1, fy1 = fx[..., None], fy[..., None]
            ox1, oy1 = offx[..., None], offy[..., None]
            lin = (t00 * (1.0 - fx1) + t10 * fx1) * (1.0 - fy1) + (
                t01 * (1.0 - fx1) + t11 * fx1
            ) * fy1
            ctr = (t00 * (1.0 - ox1) + t10 * ox1) * (1.0 - oy1) + (
                t01 * (1.0 - ox1) + t11 * ox1
            ) * oy1

            edge_w = np.array([0.30, 0.59, 0.11, 0.50])
            d_main = np.sum(np.abs(t00 - t11) * edge_w, axis=-1)
            d_anti = np.sum(np.abs(t10 - t01) * edge_w, axis=-1)
            eta = (d_main - d_anti) / (d_main + d_anti + 0.04)

            tri_anti = np.minimum(fx * fy, omfx * omfy)
            tri_main = np.minimum(fx * omfy, omfx * fy)
            tri_k = np.where(eta >= 0.0, eta * tri_anti, eta * tri_main)
            diag_add = (0.80 * tri_k)[..., None] * ((t10 + t01) - (t00 + t11))

            tc12x, tc12y = u00 + offx * inv_x, v00 + offy * inv_y
            tw = _sample_bilinear(mips[0], u00 - inv_x, tc12y, address)
            te = _sample_bilinear(mips[0], u11 + inv_x, tc12y, address)
            tn = _sample_bilinear(mips[0], tc12x, v00 - inv_y, address)
            ts = _sample_bilinear(mips[0], tc12x, v11 + inv_y, address)

            inv_sum = 1.0 / (w12x + w12y - w12x * w12y)
            dx_det = (w0x[..., None] * (tw - ctr) + w3x[..., None] * (te - ctr)) * (w12y * inv_sum)[
                ..., None
            ]
            dy_det = (w0y[..., None] * (tn - ctr) + w3y[..., None] * (ts - ctr)) * (w12x * inv_sum)[
                ..., None
            ]

            gx_guard = np.clip(
                1.0
                - np.maximum(np.abs(tw[..., 3] - ctr[..., 3]), np.abs(te[..., 3] - ctr[..., 3])),
                0.0,
                1.0,
            )
            gy_guard = np.clip(
                1.0
                - np.maximum(np.abs(tn[..., 3] - ctr[..., 3]), np.abs(ts[..., 3] - ctr[..., 3])),
                0.0,
                1.0,
            )

            recon = ctr + diag_add
            recon[..., :3] += (
                dx_det[..., :3] * gx_guard[..., None] + dy_det[..., :3] * gy_guard[..., None]
            )
            recon[..., 3] += dx_det[..., 3] + dy_det[..., 3]
            recon = np.clip(recon, lo4, hi4)
            blend = (strength * recon_mask[mag])[..., None]
            tex_color[mag] = np.clip(lin + blend * (recon - lin), lo4, hi4)

        non_mag = ~mag
        if np.any(non_mag):
            rho_min_sq = np.maximum(0.0, 0.5 * (trace[non_mag] - disc[non_mag]))
            aniso_sq = rho_max_sq[non_mag] / np.maximum(rho_min_sq, 1e-6)
            oblique_w = (
                strength01
                * _smoothstep(0.85, 3.60, rho_max_sq[non_mag])
                * _smoothstep(2.25, 10.0, aniso_sq)
            )
            idx_non = np.flatnonzero(non_mag)
            ob = oblique_w > 0.001
            if np.any(ob):
                i_ob = idx_non[ob]
                a_o = a.ravel()[i_ob]
                c_o = c.ravel()[i_ob]
                b_o = b.ravel()[i_ob]
                rm_o = rho_max_sq.ravel()[i_ob]
                vx = np.where(a_o >= c_o, rm_o - c_o, b_o)
                vy = np.where(a_o >= c_o, b_o, rm_o - a_o)
                inv_l = 1.0 / np.sqrt(np.maximum(vx * vx + vy * vy, 1e-12))
                sx, sy = vx * inv_l, vy * inv_l
                dux_o, dvx_o = dux.ravel()[i_ob], dvx.ravel()[i_ob]
                duy_o, dvy_o = duy.ravel()[i_ob], dvy.ravel()[i_ob]
                maj_u = sx * dux_o + sy * duy_o
                maj_v = sx * dvx_o + sy * dvy_o
                k = 0.22 * oblique_w[ob]
                ou, ov = k * maj_u, k * maj_v
                u_o, v_o = u.ravel()[i_ob], v.ravel()[i_ob]
                t1 = _sample_aniso16(
                    mips, u_o + ou, v_o + ov, dux_o, dvx_o, duy_o, dvy_o, trilinear, address
                )
                t2 = _sample_aniso16(
                    mips, u_o - ou, v_o - ov, dux_o, dvx_o, duy_o, dvy_o, trilinear, address
                )
                tex_color.reshape(-1, 4)[i_ob] = 0.5 * (t1 + t2)
            plain = ~ob
            if np.any(plain):
                i_pl = idx_non[plain]
                tex_color.reshape(-1, 4)[i_pl] = _sample_aniso16(
                    mips,
                    u.ravel()[i_pl],
                    v.ravel()[i_pl],
                    dux.ravel()[i_pl],
                    dvx.ravel()[i_pl],
                    duy.ravel()[i_pl],
                    dvy.ravel()[i_pl],
                    trilinear,
                    address,
                )

    if diffuse is None:
        diff_arr = np.ones(u.shape + (4,), dtype=np.float64)
    else:
        diff_arr = np.broadcast_to(np.asarray(diffuse, dtype=np.float64), u.shape + (4,))
    if specular is None:
        spec_arr = np.zeros(u.shape + (4,), dtype=np.float64)
    else:
        spec_arr = np.broadcast_to(np.asarray(specular, dtype=np.float64), u.shape + (4,))

    out = np.empty_like(tex_color)
    out[..., :3] = tex_color[..., :3] * diff_arr[..., :3] + spec_arr[..., :3] * has_spec
    out[..., 3] = tex_color[..., 3] * diff_arr[..., 3]
    return np.clip(out, 0.0, 1.0)


class SceneShaderCompile(unittest.TestCase):
    def test_fxc_ps30_contract(self):
        self.assertTrue(SHADER.is_file(), f"missing {SHADER}")
        if FXC is None:
            self.skipTest("Set SKY3_FXC to run the Windows SDK compile check")
        self.assertTrue(FXC.is_file(), f"missing fxc.exe at {FXC}")
        with tempfile.TemporaryDirectory() as tmp:
            asm_path = Path(tmp) / "scene.asm"
            pso_path = Path(tmp) / "scene.pso"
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
        self.assertIn("dcl_color v1", asm)
        self.assertIn("dcl_color1 v2", asm)
        self.assertIn("dcl_2d s0", asm)
        self.assertIn("oC0.xyz", asm)
        self.assertIn("oC0.w", asm)

        # Gradients must be evaluated in uniform control flow before dynamic branching.
        first_if = asm.index("if_lt ")
        self.assertLess(asm.index("dsx "), first_if)
        self.assertLess(asm.index("dsy "), first_if)

        slots_match = re.search(r"approximately (\d+) instruction slots used", asm)
        self.assertIsNotNone(slots_match)
        self.assertLess(int(slots_match.group(1)), 260)


class SceneShaderBehavior(unittest.TestCase):
    def test_fixed_function_fallback_and_lighting(self):
        rng = np.random.default_rng(1)
        tex = rng.uniform(0.05, 0.95, (32, 32, 4))
        mips = _build_mips(tex)
        u = np.linspace(0.03, 0.97, 25)
        v = np.linspace(0.91, 0.09, 25)
        diffuse = np.array([0.85, 0.72, 0.60, 0.75])
        specular = np.array([0.30, 0.25, 0.20, 1.0])

        for has_spec in (0.0, 1.0):
            for d_step in (0.005, 0.06):
                out = eval_scene_shader(
                    mips,
                    u,
                    v,
                    d_step,
                    0.0,
                    0.0,
                    d_step,
                    c0=(1 / 32, 1 / 32, 0.0, has_spec),
                    diffuse=diffuse,
                    specular=specular,
                )
                base = _sample_aniso16(
                    mips,
                    u,
                    v,
                    np.full_like(u, d_step),
                    np.zeros_like(u),
                    np.zeros_like(u),
                    np.full_like(u, d_step),
                )
                expected = np.empty_like(base)
                expected[..., :3] = base[..., :3] * diffuse[:3] + specular[:3] * has_spec
                expected[..., 3] = base[..., 3] * diffuse[3]
                expected = np.clip(expected, 0.0, 1.0)
                self.assertLess(np.max(np.abs(out - expected)), 1e-6)

    def test_zero_overshoot_and_zero_halo(self):
        # 2-texel narrow shelf: 0.0 -> 0.4, 0.4 -> 1.0
        stair = np.zeros((16, 16, 4))
        stair[..., 3] = 1.0
        stair[:, 6:8, :3] = 0.4
        stair[:, 8:14, :3] = 1.0
        mips_s = _build_mips(stair)
        xs = np.linspace(6.5, 7.5, 33) / 16.0
        ys = np.full_like(xs, 8.5 / 16.0)
        for strength in (1.0, 1.5):
            out = eval_scene_shader(
                mips_s, xs, ys, 0.01, 0.0, 0.0, 0.01, c0=(1 / 16, 1 / 16, strength, 0.0)
            )
            self.assertAlmostEqual(float(out[..., :3].min()), 0.4, places=6)
            self.assertAlmostEqual(float(out[..., :3].max()), 0.4, places=6)

        # 2-texel bright bar: 0.2 -> 0.7 -> 0.2
        bar = np.full((16, 16, 4), 0.2)
        bar[..., 3] = 1.0
        bar[:, 7:9, :3] = 0.7
        mips_b = _build_mips(bar)
        xs2 = np.linspace(4.0, 12.0, 129) / 16.0
        ys2 = np.full_like(xs2, 8.5 / 16.0)
        for strength in (1.0, 1.5):
            out = eval_scene_shader(
                mips_b, xs2, ys2, 0.01, 0.0, 0.0, 0.01, c0=(1 / 16, 1 / 16, strength, 0.0)
            )
            self.assertGreaterEqual(float(out[..., :3].min()), 0.2 - 1e-7)
            self.assertLessEqual(float(out[..., :3].max()), 0.7 + 1e-7)

    def test_linear_gradient_and_texel_center_identity(self):
        yy, xx = np.mgrid[0:32, 0:32]
        grad = np.zeros((32, 32, 4))
        grad[..., 0] = (xx * 0.6 + yy * 0.4) / 32.0
        grad[..., 1] = (xx * 0.2 + yy * 0.7) / 32.0
        grad[..., 2] = (xx * 0.5 + yy * 0.3) / 32.0
        grad[..., 3] = 1.0
        mips = _build_mips(grad)

        gy, gx = np.mgrid[8 * 4 : 24 * 4, 8 * 4 : 24 * 4] / (32.0 * 4.0)
        gt = np.stack(
            [
                ((gx * 32 - 0.5) * 0.6 + (gy * 32 - 0.5) * 0.4) / 32.0,
                ((gx * 32 - 0.5) * 0.2 + (gy * 32 - 0.5) * 0.7) / 32.0,
                ((gx * 32 - 0.5) * 0.5 + (gy * 32 - 0.5) * 0.3) / 32.0,
            ],
            axis=-1,
        )
        for strength in (1.0, 1.5):
            out = eval_scene_shader(
                mips, gx, gy, 1 / 128, 0.0, 0.0, 1 / 128, c0=(1 / 32, 1 / 32, strength, 0.0)
            )
            self.assertLess(float(np.max(np.abs(out[..., :3] - gt))), 5e-4)

        # Exact texel-center interpolation (no half-texel shift)
        cy = (np.arange(4, 28) + 0.5) / 32.0
        cx = (np.arange(4, 28) + 0.5) / 32.0
        out_c = eval_scene_shader(
            mips, cx, cy, 1 / 128, 0.0, 0.0, 1 / 128, c0=(1 / 32, 1 / 32, 1.0, 0.0)
        )
        self.assertLess(
            float(np.max(np.abs(out_c - grad[np.arange(4, 28), np.arange(4, 28)]))), 1e-6
        )

    def test_magnification_beats_bilinear_without_tone_drift(self):
        sub = 8
        sy, sx = np.mgrid[0 : 32 * sub, 0 : 32 * sub] / float(sub)
        ang = np.deg2rad(35.0)
        edge = np.clip(0.5 + ((sx - 16.0) * np.sin(ang) - (sy - 16.0) * np.cos(ang)) * 2.0, 0, 1)
        ring = np.clip(1.0 - np.abs(np.hypot(sx - 16.0, sy - 16.0) - 8.5) * 1.4, 0, 1)
        gt_hi = np.clip(0.20 + 0.45 * edge + 0.30 * ring, 0.0, 1.0)
        tex = np.ones((32, 32, 4))
        tex[..., :3] = gt_hi.reshape(32, sub, 32, sub).mean(axis=(1, 3))[..., None]
        mips = _build_mips(tex)

        ey, ex = np.mgrid[5 * 4 : 27 * 4, 5 * 4 : 27 * 4]
        eu = (ex + 0.5) / (32.0 * 4.0)
        ev = (ey + 0.5) / (32.0 * 4.0)
        sx_e, sy_e = eu * 32.0, ev * 32.0
        e_ev = np.clip(
            0.5 + ((sx_e - 16.0) * np.sin(ang) - (sy_e - 16.0) * np.cos(ang)) * 2.0, 0, 1
        )
        r_ev = np.clip(1.0 - np.abs(np.hypot(sx_e - 16.0, sy_e - 16.0) - 8.5) * 1.4, 0, 1)
        gt = np.clip(0.20 + 0.45 * e_ev + 0.30 * r_ev, 0.0, 1.0)

        out_bilin = eval_scene_shader(
            mips, eu, ev, 1 / 128, 0.0, 0.0, 1 / 128, c0=(1 / 32, 1 / 32, 0.0, 0.0)
        )[..., 0]
        out_edarc = eval_scene_shader(
            mips, eu, ev, 1 / 128, 0.0, 0.0, 1 / 128, c0=(1 / 32, 1 / 32, 1.0, 0.0)
        )[..., 0]

        psnr_b = -20.0 * np.log10(np.sqrt(np.mean((out_bilin - gt) ** 2)))
        psnr_e = -20.0 * np.log10(np.sqrt(np.mean((out_edarc - gt) ** 2)))
        self.assertGreater(psnr_e - psnr_b, 1.5)
        self.assertLess(abs(float(out_edarc.mean() - out_bilin.mean())), 2e-3)

    def test_alpha_boundary_guard_blocks_empty_texel_bleed(self):
        for bg in ([0.0, 0.0, 0.0, 0.0], [1.0, 0.0, 1.0, 0.0]):
            leaf = np.zeros((16, 16, 4))
            leaf[:, :] = bg
            for x in range(2, 9):
                leaf[:, x] = [0.15, 0.30 + 0.04 * (x - 2), 0.12, 1.0]
            mips = _build_mips(leaf)
            xs = np.linspace(7.5, 8.5, 33) / 16.0
            ys = np.full_like(xs, 8.5 / 16.0)
            out = eval_scene_shader(
                mips, xs, ys, 0.01, 0.0, 0.0, 0.01, c0=(1 / 16, 1 / 16, 1.0, 0.0)
            )
            self.assertLess(float(np.max(np.abs(out[:, 0] - 0.15))), 1e-6)
            self.assertAlmostEqual(float(out[:, 3].min()), 1.0, places=6)

        # Alpha-cutout 0.5 contour stays centered at edge midpoint
        cutout = np.zeros((16, 16, 4))
        cutout[:, :8] = [0.4, 0.7, 0.3, 1.0]
        mips_c = _build_mips(cutout)
        mid = eval_scene_shader(
            mips_c,
            np.array([8.0 / 16.0]),
            np.array([8.5 / 16.0]),
            0.01,
            0.0,
            0.0,
            0.01,
            c0=(1 / 16, 1 / 16, 1.0, 0.0),
        )
        self.assertAlmostEqual(float(mid[0, 3]), 0.5, places=6)

    def test_oblique_floor_shimmer_reduction_and_transition_continuity(self):
        h = w = 256
        ty, tx = np.mgrid[0:h, 0:w]
        tex = np.ones((h, w, 4))
        pat = 0.5 + 0.35 * np.cos(2.0 * np.pi * ty / 3.0) * np.cos(2.0 * np.pi * tx / 16.0)
        tex[..., :3] = pat[..., None]
        mips = _build_mips(tex)

        ang = np.deg2rad(33.0)
        ca, sa = np.cos(ang), np.sin(ang)
        py, px = np.mgrid[0:16, 0:24].astype(np.float64)
        rmin, rmax = 0.75, 3.2
        dux = np.full_like(px, (rmin * ca) / w)
        dvx = np.full_like(px, (rmin * sa) / h)
        duy = np.full_like(px, (-rmax * sa) / w)
        dvy = np.full_like(px, (rmax * ca) / h)

        for trilinear in (True, False):
            van_frames, our_frames = [], []
            for s in range(8):
                shift = s * 0.125
                u = px * dux + (py + shift) * duy
                v = px * dvx + (py + shift) * dvy
                van_frames.append(
                    eval_scene_shader(
                        mips,
                        u,
                        v,
                        dux,
                        dvx,
                        duy,
                        dvy,
                        c0=(1 / w, 1 / h, 0.0, 0.0),
                        trilinear=trilinear,
                    )[..., 0]
                )
                our_frames.append(
                    eval_scene_shader(
                        mips,
                        u,
                        v,
                        dux,
                        dvx,
                        duy,
                        dvy,
                        c0=(1 / w, 1 / h, 1.0, 0.0),
                        trilinear=trilinear,
                    )[..., 0]
                )
            van_shimmer = float(np.mean(np.std(np.stack(van_frames, axis=0), axis=0)))
            our_shimmer = float(np.mean(np.std(np.stack(our_frames, axis=0), axis=0)))
            self.assertLess(our_shimmer, van_shimmer * 0.65)

        # Continuous transition across rho_max from 0.30 to 2.50 (no branch pop)
        rhos = np.linspace(0.30, 2.50, 120)
        u_t = np.full_like(rhos, 0.313)
        v_t = np.full_like(rhos, 0.427)
        out_t = eval_scene_shader(
            mips,
            u_t,
            v_t,
            rhos / w,
            np.zeros_like(rhos),
            np.zeros_like(rhos),
            rhos / h,
            c0=(1 / w, 1 / h, 1.0, 0.0),
        )[..., 0]
        self.assertLess(float(np.max(np.abs(np.diff(out_t)))), 0.02)

    def test_nonsquare_negative_uv_and_degenerate_inputs(self):
        rng = np.random.default_rng(9)
        tex = rng.uniform(0.1, 0.9, (128, 256, 4))
        mips = _build_mips(tex)
        u = np.array([-37.41, 0.0, 0.5, 42.83])
        v = np.array([19.22, -0.001, 1.0, -51.17])
        for d in (0.0, 0.002, 0.05, 50.0):
            for c0 in (
                (1 / 256, 1 / 128, 1.0, 1.0),
                (1 / 256, 1 / 128, -2.0, 0.0),
                (1 / 256, 1 / 128, 10.0, 3.0),
                (0.0, 0.0, 1.0, 0.0),
            ):
                out = eval_scene_shader(
                    mips,
                    u,
                    v,
                    d,
                    0.0,
                    0.0,
                    d,
                    c0=c0,
                    diffuse=[0.9, 0.8, 0.7, 0.6],
                    specular=[0.2, 0.1, 0.05, 1.0],
                )
                self.assertTrue(np.all(np.isfinite(out)))
                self.assertGreaterEqual(float(out.min()), 0.0)
                self.assertLessEqual(float(out.max()), 1.0)


if __name__ == "__main__":
    unittest.main()
