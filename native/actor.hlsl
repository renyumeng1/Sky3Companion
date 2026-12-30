// SPDX-License-Identifier: MIT
// Sample the game's own frame directly at the projected pixel positions.
// The same reconstruction is used in the depth and translucent passes.
// No temporal history or colour from the backdrop enters this calculation.
sampler2D sprite : register(s0);
float4 cfg : register(c0); // native texel size, detail, directionality, specular

float4 sample_cell(float2 index) {
    // Transparent pixels in one cel sometimes retain RGB from another.
    float4 t = tex2Dlod(sprite,float4((index+.5)*cfg.x,0,0));
    return float4(t.rgb*t.a,t.a);
}

float value(float4 v) {
    // A small coverage term makes a dark silhouette contribute to orientation.
    return dot(v,float4(.24,.55,.13,.08));
}

// Four compact radial kernels in parallel. The tensor stretches the support
// along a contour and narrows it across the contour. The second lobe
// compensates for the original reduction without extrapolating distant ink.
float4 taps(float4 x,float4 y,float3 metric) {
    float4 r2 = min(4.0,x*x*metric.x+y*y*metric.y+x*y*metric.z);
    float4 gate = saturate(1.0-.25*r2);
    // Bring the extended tangent support continuously to zero at the
    // sampled footprint. Otherwise an outer tap pops at integer texels.
    float4 border=saturate((2.0-max(abs(x),abs(y)))*2.0);
    return (1.0-r2)*gate*gate*border/(1.0+.96*r2);
}

float4 quad(float4 a,float4 b,float4 c,float4 d,float2 q) {
    return lerp(lerp(a,b,q.x),lerp(c,d,q.x),q.y);
}

// Fit the two ends of a short local colour transition from its weighted
// moments. For a two-tone edge the variance is t(1-t)*span^2 and the
// third moment divided by variance is (1-2t)*span. Recover a subpixel
// crossing without assigning a fixed palette to an actor. A third tone
// raises the residual and turns this off on painted gradients and corners.
float3 contour(float4 m,float4 w,float3 a,float3 b,float3 c,float3 d,
               float3 base,float amount) {
    float mu=dot(m,w);
    float4 diff=m-mu;
    float4 squared=diff*diff;
    float variance=dot(w,squared);
    float skew=dot(w,squared*diff)/(variance+.0001);
    float span=sqrt(skew*skew+4*variance+.0001);
    float4 residual=squared-skew*diff-variance;
    float noise=dot(w,residual*residual)/(variance*span*span+.0001);
    float confidence=smoothstep(.00075,.006,variance)*(1-smoothstep(.022,.18,noise));
    float luma=dot(base,float3(.24,.55,.13))+.08;
    float t=saturate(.5+(luma-mu-.5*skew)/span);
    float refined=smoothstep(.324,.676,t);
    float4 k=w*diff;
    float3 axis=(k.x*a+k.y*b+k.z*c+k.w*d)/(variance+.0005);
    return base+amount*confidence*clamp((refined-t)*span*axis,-.134,.134);
}

float4 main(float2 uv:TEXCOORD0,float4 diffuse:COLOR0,float4 specular:COLOR1):COLOR0 {
    float2 p=uv/cfg.x-.5;
    float2 base=floor(p), f=frac(p);
    float4 a=sample_cell(base);
    float4 b=sample_cell(base+float2(1,0));
    float4 c=sample_cell(base+float2(0,1));
    float4 d=sample_cell(base+float2(1,1));
    [branch] if(a.a+b.a+c.a+d.a<.0001) return 0;

    float4 u0=sample_cell(base+float2(0,-1));
    float4 u1=sample_cell(base+float2(1,-1));
    float4 v0=sample_cell(base+float2(0,2));
    float4 v1=sample_cell(base+float2(1,2));
    float4 l0=sample_cell(base+float2(-1,0));
    float4 l1=sample_cell(base+float2(-1,1));
    float4 r0=sample_cell(base+float2(2,0));
    float4 r1=sample_cell(base+float2(2,1));
    float4 m=float4(value(a),value(b),value(c),value(d));
    float4 gx=float4(m.y-value(l0),value(r0)-m.x,m.w-value(l1),value(r1)-m.z);
    float4 gy=float4(m.z-value(u0),m.w-value(u1),value(v0)-m.x,value(v1)-m.y);
    // Keep corners isotropic and let repeated weak colours form smooth ramps.
    float4 weights=float4(1-f.x,f.x,1-f.x,f.x)*float4(1-f.y,1-f.y,f.y,f.y);
    float xx=dot(gx*gx,weights), yy=dot(gy*gy,weights), xy=dot(gx*gy,weights);
    float k=.435*cfg.z/(.028+xx+yy);
    float tilt=(xx-yy)*k;
    float3 metric=float3(.955+tilt,.955-tilt,4*xy*k);
    float4 x=float4(0,1,0,1)-f.x;
    float4 y=float4(0,0,1,1)-f.y;
    float4 nearW=taps(x,y,metric);
    float4 vertW=taps(x,float4(-1,-1,2,2)-f.y,metric);
    float4 sideW=taps(float4(-1,-1,2,2)-f.x,float4(0,1,0,1)-f.y,metric);
    float4 t=nearW.x*a+nearW.y*b+nearW.z*c+nearW.w*d;
    t+=vertW.x*u0+vertW.y*u1+vertW.z*v0+vertW.w*v1;
    t+=sideW.x*l0+sideW.y*l1+sideW.z*r0+sideW.w*r1;
    t/=max(.125,dot(nearW+vertW+sideW,float4(1,1,1,1)));
    float4 center=quad(a,b,c,d,f);
    float4 outside=quad(l0,a,l1,c,f)+quad(b,r0,d,r1,f)
                  +quad(u0,u1,a,b,f)+quad(c,d,v0,v1,f);
    float3 low=min(min(a.rgb,b.rgb),min(c.rgb,d.rgb));
    float3 high=max(max(a.rgb,b.rgb),max(c.rgb,d.rgb));
    float opaque=saturate((min(min(a.a,b.a),min(c.a,d.a))-.55)*3);
    float3 normal=t.rgb/max(.075,t.a);
    float3 flat=center.rgb/max(.001,center.a);
    // Deconvolve short transitions in the interior. Bound the correction
    // per channel to keep the highlights on eyes and brass trim distinct.
    float3 detail=normal-outside.rgb/max(.08,outside.a);
    float contrast=dot(high-low,float3(.27,.60,.13));
    float gain=.35-.207*smoothstep(.12,.39,contrast);
    float3 bounded=lerp(flat,clamp(normal,low,high),.80);
    bounded=contour(m,weights,a.rgb,b.rgb,c.rgb,d.rgb,bounded,.80*opaque);
    float3 change=lerp(dot(detail,float3(.27,.60,.13)).xxx,detail,.44)*gain;
    float3 dark=min(.045,.15*saturate(bounded));
    float3 light=min(.046,.16*saturate(1-bounded));
    float3 restored=clamp(bounded+clamp(change,-dark,light),low-dark,high+light);
    // Resolve original ink boundaries as narrow lines. Base their width on
    // the slope of the source, so a smooth shadow never becomes a stripe.
    float2 slope=float2(lerp(m.y-m.x,m.w-m.z,f.y),lerp(m.z-m.x,m.w-m.y,f.x));
    float steep=length(slope);
    float level=dot(flat,float3(.24,.55,.13))+.08;
    float3 across=(level-float3(.248,.423,.645))/max(.08,steep);
    float3 marks=saturate(1-across*across*22.0);
    float3 rims=saturate(1-(across-.19)*(across-.19)*24.0);
    float power=smoothstep(.082,.254,steep);
    float ink=dot(marks*marks,float3(.291,.197,.105));
    float tint=dot(rims*rims,float3(.022,.037,.024));
    restored+=power*(tint*(1-restored)-ink*restored);
    float3 edge=lerp(flat,saturate(normal),smoothstep(.17,.83,t.a)*.64);
    float3 rgb=lerp(flat,lerp(edge,restored,opaque),cfg.y);
    float extent=max(max(a.a,b.a),max(c.a,d.a))-min(min(a.a,b.a),min(c.a,d.a));
    float coverage=lerp(center.a,saturate(t.a),.22*saturate(cfg.y));
    coverage=lerp(coverage,smoothstep(.19,.81,coverage),.76*smoothstep(.50,.93,extent)*cfg.z);
    return saturate(float4(rgb*diffuse.rgb+specular.rgb*cfg.w,coverage*diffuse.a));
}
