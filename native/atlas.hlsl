// SPDX-License-Identifier: MIT
// 12-tap Structure-Tensor Directed EWA-Lanczos2 + Catmull-Rom 2x texture cache shader (ps_3_0).

sampler2D s0 : register(s0);
float4 c0 : register(c0); // (1/width, 1/height, strength, 0)

float4 CleanTap(float4 t, float3 fillRgb, float alphaBias)
{
    float av = saturate(t.a * 8.0 + alphaBias);
    return float4(lerp(fillRgb, t.rgb, av), t.a);
}

float TapSignal(float4 t)
{
    return dot(t, float4(0.299, 0.587, 0.114, 0.50));
}

float4 EwaWeights4(float4 ox, float oy, float2 ts, float2 ns)
{
    float4 dt = ox * ts.x + oy * ts.y;
    float4 dn = ox * ns.x + oy * ns.y;
    float4 u = min(dt * dt + dn * dn, 4.0);
    float4 win = 1.0 - 0.25 * u;
    float4 q = 0.45 * u - 1.0;
    return (q * q - 0.3025) * (win * win);
}

float2 EwaWeights2(float2 ox, float oy, float2 ts, float2 ns)
{
    float2 dt = ox * ts.x + oy * ts.y;
    float2 dn = ox * ns.x + oy * ns.y;
    float2 u = min(dt * dt + dn * dn, 4.0);
    float2 win = 1.0 - 0.25 * u;
    float2 q = 0.45 * u - 1.0;
    return (q * q - 0.3025) * (win * win);
}

float4 main(float2 uv : TEXCOORD0) : COLOR0
{
    float strength = clamp(c0.z, 0.0, 1.5);
    float strength01 = saturate(strength);

    [branch]
    if (strength01 <= 0.001)
    {
        return saturate(tex2Dlod(s0, float4(uv, 0.0, 0.0)));
    }

    float2 invSize = max(c0.xy, 1e-6);
    float2 texSize = 1.0 / invSize;

    float2 p = uv * texSize - 0.5;
    float2 i = floor(p);
    float2 f = p - i;
    float2 omf = 1.0 - f;

    float4 uCoord = (i.x + float4(-0.5, 0.5, 1.5, 2.5)) * invSize.x;
    float4 vCoord = (i.y + float4(-0.5, 0.5, 1.5, 2.5)) * invSize.y;

    // Fetch 4 central texels first for alpha-safe RGB preconditioning.
    float4 r11 = tex2Dlod(s0, float4(uCoord.y, vCoord.y, 0.0, 0.0));
    float4 r12 = tex2Dlod(s0, float4(uCoord.z, vCoord.y, 0.0, 0.0));
    float4 r21 = tex2Dlod(s0, float4(uCoord.y, vCoord.z, 0.0, 0.0));
    float4 r22 = tex2Dlod(s0, float4(uCoord.z, vCoord.z, 0.0, 0.0));

    float4 bW = float4(omf.x * omf.y, f.x * omf.y, omf.x * f.y, f.x * f.y);
    float3 linRawRgb = bW.x * r11.rgb + bW.y * r12.rgb + bW.z * r21.rgb + bW.w * r22.rgb;

    float4 aW = bW * float4(r11.a, r12.a, r21.a, r22.a);
    float aSum = dot(aW, 1.0);
    float alphaBias = (aSum > 1e-4) ? 0.0 : 1.0;
    float3 fillRgb = (aSum > 1e-4)
        ? (aW.x * r11.rgb + aW.y * r12.rgb + aW.z * r21.rgb + aW.w * r22.rgb) / max(aSum, 1e-4)
        : linRawRgb;

    float4 t11 = CleanTap(r11, fillRgb, alphaBias);
    float4 t12 = CleanTap(r12, fillRgb, alphaBias);
    float4 t21 = CleanTap(r21, fillRgb, alphaBias);
    float4 t22 = CleanTap(r22, fillRgb, alphaBias);

    // Fetch 8 outer cross taps (12-tap octagon footprint).
    float4 t01 = CleanTap(tex2Dlod(s0, float4(uCoord.y, vCoord.x, 0.0, 0.0)), fillRgb, alphaBias);
    float4 t02 = CleanTap(tex2Dlod(s0, float4(uCoord.z, vCoord.x, 0.0, 0.0)), fillRgb, alphaBias);
    float4 t10 = CleanTap(tex2Dlod(s0, float4(uCoord.x, vCoord.y, 0.0, 0.0)), fillRgb, alphaBias);
    float4 t13 = CleanTap(tex2Dlod(s0, float4(uCoord.w, vCoord.y, 0.0, 0.0)), fillRgb, alphaBias);
    float4 t20 = CleanTap(tex2Dlod(s0, float4(uCoord.x, vCoord.z, 0.0, 0.0)), fillRgb, alphaBias);
    float4 t23 = CleanTap(tex2Dlod(s0, float4(uCoord.w, vCoord.z, 0.0, 0.0)), fillRgb, alphaBias);
    float4 t31 = CleanTap(tex2Dlod(s0, float4(uCoord.y, vCoord.w, 0.0, 0.0)), fillRgb, alphaBias);
    float4 t32 = CleanTap(tex2Dlod(s0, float4(uCoord.z, vCoord.w, 0.0, 0.0)), fillRgb, alphaBias);

    // Structure tensor from central differences at (1,1),(1,2),(2,1),(2,2).
    float2 sig0 = float2(TapSignal(t01), TapSignal(t02));
    float4 sig1 = float4(TapSignal(t10), TapSignal(t11), TapSignal(t12), TapSignal(t13));
    float4 sig2 = float4(TapSignal(t20), TapSignal(t21), TapSignal(t22), TapSignal(t23));
    float2 sig3 = float2(TapSignal(t31), TapSignal(t32));

    float4 gx4 = 0.5 * float4(sig1.z - sig1.x, sig1.w - sig1.y, sig2.z - sig2.x, sig2.w - sig2.y);
    float4 gy4 = 0.5 * float4(sig2.y - sig0.x, sig2.z - sig0.y, sig3.x - sig1.y, sig3.y - sig1.z);

    float jxx = dot(bW, gx4 * gx4);
    float jyy = dot(bW, gy4 * gy4);
    float jxy = dot(bW, gx4 * gy4);

    float trace = jxx + jyy;
    float diff = jxx - jyy;
    float disc = sqrt(diff * diff + 4.0 * jxy * jxy + 1e-12);
    float lam1 = 0.5 * (trace + disc);
    float lam2 = max(0.0, 0.5 * (trace - disc));

    float mgx = dot(bW, gx4);
    float mgy = dot(bW, gy4);
    float gradVar = max(0.0, trace - (mgx * mgx + mgy * mgy));
    float aniso = (lam1 - lam2) / (lam1 + lam2 + 1e-4);
    float edgeGate = (lam1 / (lam1 + 0.008)) * (gradVar / (gradVar + 0.0025));
    float coherence = aniso * edgeGate;

    float2 nVec = (jxx >= jyy) ? float2(lam1 - jyy, jxy) : float2(jxy, lam1 - jxx);
    nVec *= rsqrt(max(dot(nVec, nVec), 1e-12));
    float2 tVec = float2(-nVec.y, nVec.x);

    float2 ts = tVec / (1.0 + 0.60 * coherence);
    float2 ns = nVec / (1.0 - 0.18 * coherence);

    // 12-tap EWA-Lanczos2 weights fused with renormalized 12-tap Catmull-Rom weights.
    float4 ox4 = float4(-1.0, 0.0, 1.0, 2.0) - f.x;
    float2 ew0 = EwaWeights2(ox4.yz, -1.0 - f.y, ts, ns);
    float4 ew1 = EwaWeights4(ox4,     0.0 - f.y, ts, ns);
    float4 ew2 = EwaWeights4(ox4,     1.0 - f.y, ts, ns);
    float2 ew3 = EwaWeights2(ox4.yz,  2.0 - f.y, ts, ns);
    float invEwaW = 1.0 / max(dot(ew1 + ew2, 1.0) + dot(ew0 + ew3, 1.0), 1e-4);

    float2 f2 = f * f;
    float2 f3 = f2 * f;
    float4 wx = float4(
        -0.5 * f.x + f2.x - 0.5 * f3.x,
         1.0 - 2.5 * f2.x + 1.5 * f3.x,
         0.5 * f.x + 2.0 * f2.x - 1.5 * f3.x,
        -0.5 * f2.x + 0.5 * f3.x
    );
    float4 wy = float4(
        -0.5 * f.y + f2.y - 0.5 * f3.y,
         1.0 - 2.5 * f2.y + 1.5 * f3.y,
         0.5 * f.y + 2.0 * f2.y - 1.5 * f3.y,
        -0.5 * f2.y + 0.5 * f3.y
    );
    float invCrW = 1.0 / (1.0 - (wx.x + wx.w) * (wy.x + wy.w));
    float ewaBlend = saturate(coherence * 1.15);

    float2 w0 = lerp((wy.x * invCrW) * wx.yz, ew0 * invEwaW, ewaBlend);
    float4 w1 = lerp((wy.y * invCrW) * wx,    ew1 * invEwaW, ewaBlend);
    float4 w2 = lerp((wy.z * invCrW) * wx,    ew2 * invEwaW, ewaBlend);
    float2 w3 = lerp((wy.w * invCrW) * wx.yz, ew3 * invEwaW, ewaBlend);

    float4 recon =
        w0.x * t01 + w0.y * t02 +
        w1.x * t10 + w1.y * t11 + w1.z * t12 + w1.w * t13 +
        w2.x * t20 + w2.y * t21 + w2.z * t22 + w2.w * t23 +
        w3.x * t31 + w3.y * t32;

    float4 lo4 = min(min(t11, t12), min(t21, t22));
    float4 hi4 = max(max(t11, t12), max(t21, t22));
    float4 linClean = bW.x * t11 + bW.y * t12 + bW.z * t21 + bW.w * t22;

    recon = clamp(recon, lo4, hi4);

    float4 baseBlended = float4(lerp(linRawRgb, linClean.rgb, strength01), linClean.a);
    float4 outColor = baseBlended + strength * (recon - linClean);
    if (c0.w > 0.5) {
        // Trace the two local colour regions through the source texel centres.
        // Keep smooth ramps and small shifts in colour; only compress the blend
        // across a coherent boundary. No cross-tile sampling beyond the sampler.
        float3 axis=hi4.rgb-lo4.rgb;
        float span=dot(axis,axis);
        float edge=smoothstep(.012,.184,span);
        float pos=saturate(dot(recon.rgb-lo4.rgb,axis)/max(span,.0001));
        float contour=smoothstep(.19,.81,pos);
        float weight=(.49+.29*aniso)*edge*strength01;
        outColor.rgb=clamp(outColor.rgb+(contour-pos)*axis*weight,lo4.rgb,hi4.rgb);
        // Alpha coverage is data (letter strokes, cut-outs, particles).
        outColor.a=linClean.a;
    }
    return saturate(clamp(outColor, min(lo4, baseBlended), max(hi4, baseBlended)));
}
