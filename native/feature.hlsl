// SPDX-License-Identifier: MIT
// One Anime4K x2 S layer. Send the same packed coefficients used for
// sprites. Input is nonnegative on the first pass, signed FP16 thereafter.
sampler2D previous : register(s0);
float4 stepSize : register(c0);
float4 bias : register(c1);
float4 plusWeights[36] : register(c2);
float4 minusWeights[36] : register(c38);

float4 main(float2 uv : TEXCOORD0) : COLOR0 {
    float4 value = bias;
    [unroll]
    for (int j = 0; j < 3; ++j) {
        [unroll]
        for (int i = 0; i < 3; ++i) {
            int k = (j * 3 + i) * 4;
            float2 tap = uv + float2(i - 1, j - 1) * stepSize.xy;
            float4 v = tex2Dlod(previous, float4(tap, 0.0, 0.0));
            float4 p = max(v, 0.0), n = max(-v, 0.0);
            value += plusWeights[k] * p.x + plusWeights[k+1] * p.y
                   + plusWeights[k+2] * p.z + plusWeights[k+3] * p.w;
            value += minusWeights[k] * n.x + minusWeights[k+1] * n.y
                   + minusWeights[k+2] * n.z + minusWeights[k+3] * n.w;
        }
    }
    return value;
}
