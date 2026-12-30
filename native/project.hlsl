// SPDX-License-Identifier: MIT
// The field renderer also submits pre-transformed meshes (FVF 2C4).
// Re-express them in clip coordinates so they follow the larger viewport.
float4 projection:register(c0);
struct V {
    float4 position:POSITION0;
    float4 diffuse:COLOR0;
    float4 specular:COLOR1;
    float2 uv:TEXCOORD0;
    float2 uv2:TEXCOORD1;
};
V main(V v, out float fog:FOG) {
    V o=v;
    float w=1.0/max(0.000001,v.position.w);
    o.position=float4(v.position.xy*projection.xy+float2(-1,1),v.position.z,1)*w;
    // XYZRHW meshes carry the game's precomputed fog factor in specular
    // alpha. Once a vertex shader is bound, DX9 reads oFog instead.
    fog=v.specular.a;
    return o;
}
