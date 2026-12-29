// SPDX-License-Identifier: MIT
// Reconstruct the four subpixels of each scene texel. Keep the alpha
// coverage from the edge-aware sampler instead of inferring opacity.
#define main sampleAtlas
#include "atlas.hlsl"
#undef main
sampler2D detail : register(s1);

float4 main(float2 uv : TEXCOORD0) : COLOR0 {
    float4 anchored = sampleAtlas(uv);
    float4 base = tex2Dlod(s0, float4(uv, 0, 0));
    float2 quadrant = step(0.5, frac(uv / max(c0.xy, 1e-6)));
    float4 sub = tex2Dlod(detail, float4(uv, 0, 0));
    float2 row = lerp(sub.xy, sub.zw, quadrant.y);
    float residual = clamp(lerp(row.x, row.y, quadrant.x), -0.18, 0.18);
    float clear = smoothstep(0.65, 1.0, min(base.a, anchored.a));
    float amount = clamp(c0.z, 0.0, 1.4);
    float3 enhanced = base.rgb + residual * amount;
    anchored.rgb = lerp(anchored.rgb, saturate(enhanced), clear * 0.82);
    return anchored;
}
