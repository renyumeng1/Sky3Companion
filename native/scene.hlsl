// SPDX-License-Identifier: MIT
// Edge-Directed Anti-Ringing Cubic (ED-ARC) + Oblique Tent-AF scene sampler (ps_3_0).

sampler2D s0 : register(s0);
float4 c0 : register(c0); // (1/width, 1/height, strength, hasSpecular[0/1])

float4 main(
    float2 uv : TEXCOORD0,
    float4 diffuse : COLOR0,
    float4 specular : COLOR1
) : COLOR0
{
    float2 dx = ddx(uv);
    float2 dy = ddy(uv);

    float strength = clamp(c0.z, 0.0, 1.5);
    float strength01 = saturate(strength);
    float4 texColor;

    [branch]
    if (strength01 > 0.001)
    {
        float2 invSize = max(c0.xy, 1e-6);
        float2 texSize = 1.0 / invSize;

        float2 gx = dx * texSize;
        float2 gy = dy * texSize;

        float a = dot(gx, gx);
        float c = dot(gy, gy);
        float b = dot(gx, gy);
        float trace = a + c;
        float diff = a - c;
        float disc = sqrt(diff * diff + 4.0 * b * b + 1e-12);
        float rhoMaxSq = 0.5 * (trace + disc);

        float reconMask = 1.0 - smoothstep(0.18, 0.72, rhoMaxSq);
        float reconWeight = strength01 * reconMask;

        [branch]
        if (reconWeight > 0.001)
        {
            float2 p = uv * texSize - 0.5;
            float2 i = floor(p);
            float2 f = p - i;
            float2 omf = 1.0 - f;
            float2 ff = f * omf;

            float2 w12 = 1.0 + 0.5 * ff;
            float2 w0 = -0.5 * ff * omf;
            float2 w3 = -0.5 * ff * f;
            float2 w2 = f + 0.5 * ff * (3.0 * f - 1.0);
            float2 off12 = w2 / w12;

            float2 uv00 = (i + 0.5) * invSize;
            float2 uv11 = uv00 + invSize;
            float4 t00 = tex2Dlod(s0, float4(uv00, 0.0, 0.0));
            float4 t10 = tex2Dlod(s0, float4(uv11.x, uv00.y, 0.0, 0.0));
            float4 t01 = tex2Dlod(s0, float4(uv00.x, uv11.y, 0.0, 0.0));
            float4 t11 = tex2Dlod(s0, float4(uv11, 0.0, 0.0));

            float4 lo4 = min(min(t00, t10), min(t01, t11));
            float4 hi4 = max(max(t00, t10), max(t01, t11));
            float4 lin = lerp(lerp(t00, t10, f.x), lerp(t01, t11, f.x), f.y);
            float4 ctr = lerp(lerp(t00, t10, off12.x), lerp(t01, t11, off12.x), off12.y);

            float4 edgeW = float4(0.30, 0.59, 0.11, 0.50);
            float dMain = dot(abs(t00 - t11), edgeW);
            float dAnti = dot(abs(t10 - t01), edgeW);
            float eta = (dMain - dAnti) / (dMain + dAnti + 0.04);

            float triAnti = min(f.x * f.y, omf.x * omf.y);
            float triMain = min(f.x * omf.y, omf.x * f.y);
            float triK = (eta >= 0.0) ? (eta * triAnti) : (eta * triMain);
            float4 diagAdd = (0.80 * triK) * ((t10 + t01) - (t00 + t11));

            float2 tc12 = uv00 + off12 * invSize;
            float4 tW = tex2Dlod(s0, float4(uv00.x - invSize.x, tc12.y, 0.0, 0.0));
            float4 tE = tex2Dlod(s0, float4(uv11.x + invSize.x, tc12.y, 0.0, 0.0));
            float4 tN = tex2Dlod(s0, float4(tc12.x, uv00.y - invSize.y, 0.0, 0.0));
            float4 tS = tex2Dlod(s0, float4(tc12.x, uv11.y + invSize.y, 0.0, 0.0));

            float invSum = 1.0 / (w12.x + w12.y - w12.x * w12.y);
            float4 dxDet = (w0.x * (tW - ctr) + w3.x * (tE - ctr)) * (w12.y * invSum);
            float4 dyDet = (w0.y * (tN - ctr) + w3.y * (tS - ctr)) * (w12.x * invSum);

            float gX = saturate(1.0 - max(abs(tW.a - ctr.a), abs(tE.a - ctr.a)));
            float gY = saturate(1.0 - max(abs(tN.a - ctr.a), abs(tS.a - ctr.a)));

            float4 recon = ctr + diagAdd;
            recon.rgb += dxDet.rgb * gX + dyDet.rgb * gY;
            recon.a += dxDet.a + dyDet.a;

            recon = clamp(recon, lo4, hi4);
            texColor = clamp(lin + (strength * reconMask) * (recon - lin), lo4, hi4);
        }
        else
        {
            float rhoMinSq = max(0.0, 0.5 * (trace - disc));
            float anisoSq = rhoMaxSq / max(rhoMinSq, 1e-6);
            float obliqueWeight = strength01
                * smoothstep(0.85, 3.60, rhoMaxSq)
                * smoothstep(2.25, 10.0, anisoSq);

            [branch]
            if (obliqueWeight > 0.001)
            {
                float2 v = (a >= c) ? float2(rhoMaxSq - c, b) : float2(b, rhoMaxSq - a);
                float2 s = v * rsqrt(max(dot(v, v), 1e-12));
                float2 maj = s.x * dx + s.y * dy;
                float2 off = (0.22 * obliqueWeight) * maj;
                texColor = 0.5 * (
                    tex2Dgrad(s0, uv + off, dx, dy) +
                    tex2Dgrad(s0, uv - off, dx, dy)
                );
            }
            else
            {
                texColor = tex2Dgrad(s0, uv, dx, dy);
            }
        }
    }
    else
    {
        texColor = tex2Dgrad(s0, uv, dx, dy);
    }

    float4 outColor;
    outColor.rgb = texColor.rgb * diffuse.rgb + specular.rgb * saturate(c0.w);
    outColor.a = texColor.a * diffuse.a;
    return saturate(outColor);
}
