// SPDX-License-Identifier: MIT
// Sprite atlases, spell effects, text, portraits and menus. Do not sharpen
// across transparent gaps. Keep minification and the original alpha test.
sampler2D image : register(s0);
float4 config : register(c0);

float4 main(float2 uv : TEXCOORD0, float4 diffuse : COLOR0, float4 specular : COLOR1) : COLOR0 {
    float2 texel = max(config.xy, 0.000001);
    float2 p = uv / texel - 0.5;
    float2 delta = frac(p);
    float2 gx = ddx(p), gy = ddy(p);
    float density = max(dot(gx, gx), dot(gy, gy));
    float weight = saturate(config.z) * (1.0 - smoothstep(0.05, 1.00, density));
    float4 result = tex2D(image, uv);
    [branch]
    if (weight > 0.005) {
        float2 a = (floor(p) + 0.5) * texel;
        float4 tl = tex2Dlod(image, float4(a, 0, 0));
        float4 tr = tex2Dlod(image, float4(a + float2(texel.x, 0), 0, 0));
        float4 bl = tex2Dlod(image, float4(a + float2(0, texel.y), 0, 0));
        float4 br = tex2Dlod(image, float4(a + texel, 0, 0));
        float2 t = lerp(delta, delta * delta * (3.0 - 2.0 * delta), 0.58);
        float4 edge = float4(0.24, 0.49, 0.13, 0.65);
        float ad = dot(abs(tl - br), edge), bc = dot(abs(tr - bl), edge);
        float dir = (ad - bc) / (ad + bc + 0.08);
        float k = dir > 0.0 ? min(t.x*t.y, (1-t.x)*(1-t.y)) : min(t.x*(1-t.y), (1-t.x)*t.y);
        float4 filtered = lerp(lerp(tl,tr,t.x), lerp(bl,br,t.x),t.y);
        filtered += (0.78*k*dir)*((tr+bl)-(tl+br));
        filtered = clamp(filtered, min(min(tl, tr), min(bl, br)), max(max(tl, tr), max(bl, br)));
        result = lerp(result, filtered, weight);
    }
    return saturate(result * diffuse + float4(specular.rgb * config.w, 0));
}
