// SPDX-License-Identifier: MIT
// Resolve the 2 x 2 world samples before the game's own 2D pass. A small
// contrast-limited correction restores texture detail, not the stair steps
// on high contrast silhouette edges. One texel in c0 is one display pixel.
sampler2D scene : register(s0);
float4 cfg : register(c0);

float4 main(float2 uv:TEXCOORD0):COLOR0 {
    float2 x=float2(cfg.x,0), y=float2(0,cfg.y);
    float4 center=tex2D(scene,uv);
    float3 l=tex2D(scene,uv-x).rgb;
    float3 r=tex2D(scene,uv+x).rgb;
    float3 t=tex2D(scene,uv-y).rgb;
    float3 b=tex2D(scene,uv+y).rgb;
    float3 lo=min(min(l,r),min(t,b));
    float3 hi=max(max(l,r),max(t,b));
    float contrast=dot(max(center.rgb,hi)-min(center.rgb,lo),float3(.26,.62,.12));
    float limit=.19*(1-smoothstep(.16,.50,contrast));
    float3 detail=center.rgb-(l+r+t+b)*.25;
    float3 adjustment=clamp(detail*limit,-.027,.027);
    return float4(saturate(center.rgb+adjustment),center.a);
}
