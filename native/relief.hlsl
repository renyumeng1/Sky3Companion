// SPDX-License-Identifier: MIT
// A second, material-specific pass in UV space. Every placement is specified
// in the original diffuse map's texels, never in screen coordinates.
sampler2D layer : register(s0);
float4 setting : register(c0); // drawing index, coverage, inverse bake scale

float stripe(float dist, float radius) {
    return saturate((radius-abs(dist))/setting.z+0.5);
}
float disk(float dist) { return saturate(0.5-dist/setting.z); }
float repeatDist(float t, float period) { return abs(frac(t/period+0.5)-0.5)*period; }
float edgeDist(float2 p, float2 size) {
    float2 d=min(p,size-p);
    return min(d.x,d.y);
}
float3 seam(float3 base, float distance) {
    float3 shade=base*(1.0-0.69*stripe(distance,0.54));
    return shade+float3(.24,.235,.22)*stripe(distance-1.02,.38);
}
float3 fastener(float3 base,float2 d,float size,float3 tint) {
    float2 q=d/size;
    float r=length(q);
    float light=saturate(.59-dot(q,float2(.21,.41)));
    float3 metal=tint*(.33+.74*light);
    float3 rim=lerp(base,tint*(.28+.38*(1-light)),disk((r-1.36)*size));
    rim=lerp(rim,float3(.065,.064,.06),disk((r-1.08)*size));
    metal+=.35*stripe((r-.7)*size,.22)*light;
    metal*=1.0-.66*stripe(dot(q,float2(.72,-.7))*size,.16);
    return lerp(rim,metal,disk((r-.88)*size));
}
float3 plate(float3 rgb,float2 xy,float2 size,float hole) {
    float2 nearest=min(xy,size-xy);
    float distance=min(nearest.x,nearest.y);
    float3 result=seam(rgb,distance);
    result+=float3(.079,.081,.08)*stripe(distance-2.12,.22);
    result*=1-.18*stripe(distance-2.9,.23);
    return fastener(result,nearest-hole,1.72,float3(.79,.814,.8));
}
float3 safety(float3 rgb,float2 p) {
    // Two sets of raised treads. Break the strokes at the inlaid crossings.
    float2 u=float2(p.x+p.y,p.x-p.y);
    float2 band=(frac((u-float2(1,0))/16.0+.5)-.5)*16;
    float edge=abs(band.x)<abs(band.y)?band.x:band.y;
    float gate=saturate(max(abs(band.x),abs(band.y))-1.25);
    float3 base=rgb*(1-.25*stripe(edge+1.02,.59)*gate);
    base+=float3(.162,.158,.148)*stripe(edge-1.0,.46)*gate;
    return base;
}
#if S3_ART == 1
float3 drawMaterial(float3 rgb,float2 p) {
    if(setting.x<1.5) {
        // Flight deck. Bolts are inset six units, mesh cells are staggered.
        if(p.x<192 && p.y>=16 && p.y<64) {
            float2 q=float2(frac(p.x/64)*64,p.y-16);
            return plate(rgb,q,float2(64,48),6);
        }
        if(p.x>=192 && p.y>=54 && p.y<112) {
            float2 q=p-float2(192,54);
            if(q.x>=5 && q.x<59 && q.y>=12 && q.y<54) {
                float2 mat=abs(frac(float2(q.x+q.y,q.x-q.y)*.125+.5)-.5)*8;
                float mask=stripe(min(mat.x,mat.y),.75);
                return lerp(rgb*.36,float3(.36,.38,.39)+rgb*.35,mask);
            }
            return seam(rgb,edgeDist(q,float2(64,58)));
        }
        if(p.x>=192 && p.y>=112 && p.y<128) {
            float2 q=frac(p/16)*16-8;
            return fastener(seam(rgb,8-abs(q.y)),q,2.42,float3(.68,.68,.63));
        }
        return rgb;
    }
    if(setting.x<2.5) {
        // Cross-shaped junction. Do not engrave the neighbouring wood.
        float2 q=abs(p-128);
        float2 a=frac(p/64)*64;
        if(min(q.x,q.y)<32) {
            float2 nearest=min(a,64-a);
            float3 shaded=seam(rgb,min(nearest.x,nearest.y));
            return fastener(shaded,nearest-6,1.71,float3(.8,.81,.79));
        }
        if(min(q.x,q.y)<48 && max(q.x,q.y)>=80) {
            float axis=min(q.x,q.y);
            float3 shaded=seam(rgb,axis-32);
            return seam(shaded,48-axis);
        }
        if(min(q.x,q.y)>80) return plate(rgb,q-80,float2(48,48),6);
        return rgb;
    }
    if(setting.x<3.5) {
        if((p.x<64 && p.y<64) || (p.x>=64 && p.x<128 && p.y>=16 && p.y<48) ||
           (p.x>=176 && p.y<32)) return safety(rgb,p);
        if(p.y>=96 && p.y<144) {
            float2 q=float2(frac(p.x/24)*24,p.y);
            if(p.y>=116 && p.y<126) {
                float recess=edgeDist(float2(q.x-1,q.y-118),float2(21,6));
                return lerp(seam(rgb,recess),rgb*.31,disk(1-recess));
            }
            float inset=min(abs(113-p.y),abs(128-p.y));
            return seam(rgb,inset);
        }
        if(p.y>=144) {
            float2 xy=float2(frac((p.x+39)/128)*128,p.y-144);
            float crease=128;
            if(xy.y<24)crease=min(xy.x,128-xy.x);
            if(xy.y>=24 && xy.y<=88)crease=abs(xy.x-64);
            if(xy.y>88)crease=min(xy.x,128-xy.x);
            // Keep the rust and the factory wear visible below the drawn edges.
            float3 tone=seam(rgb,crease);
            return lerp(tone,rgb,saturate((abs(tone.r-tone.b)-.06)*2));
        }
    }
    if(setting.x<4.5 && p.x>=48 && p.x<112 && p.y<32)return safety(rgb,p);
    return rgb;
}
#elif S3_ART == 2
float3 corner(float3 rgb,float2 delta) {
    float size=delta.x+delta.y;
    float3 iron=float3(.17,.135,.13)+rgb*.28;
    iron+=float3(.67,.62,.55)*stripe(size-7.15,.34);
    iron*=1-.53*stripe(size-6.2,.47);
    iron=fastener(iron,delta-2.56,1.01,float3(.81,.75,.67));
    return lerp(rgb,iron,disk(size-7.92));
}
float3 boards(float3 rgb,float2 q,float size) {
    float axis=repeatDist(q.y,6);
    float3 wood=rgb*float3(1.05,1.023,1.005);
    wood=lerp(wood,float3(.41,.18,.073),.075);
    wood*=1.0-.47*stripe(axis,.43);
    wood+=float3(.213,.123,.065)*stripe(axis-.81,.31);
    float2 side=min(q,float2(size,32)-q);
    float d=min(side.x,side.y);
    float frame=disk(d-3.83);
    float3 bevel=rgb*float3(.82,.7,.67);
    bevel+=stripe(d-2.58,.48)*float3(.23,.142,.086);
    wood=lerp(wood,bevel,frame);
    wood*=1-.63*stripe(d-3.63,.36);
    return corner(wood,side);
}
float3 drawMaterial(float3 rgb,float2 p) {
    if(p.y>=128 && p.y<192 && p.x<160) {
        float start=p.x<32?0:(p.x<80?32:(p.x<112?80:112));
        return boards(rgb,float2(p.x-start,frac(p.y/32)*32),start==0 || start==80 ? 32:48);
    }
    if(p.y<64 && p.x>=128) {
        float2 q=p-128*float2(1,0);
        float axis=repeatDist(q.x,8);
        float hoop=repeatDist(q.y,31.5);
        float3 wood=rgb*(1-.61*stripe(axis,.43))+float3(.12,.086,.04)*stripe(axis-.9,.32);
        float3 iron=seam(rgb,hoop-1.51);
        return lerp(wood,iron,disk(hoop-2.06));
    }
    if(p.y<64 && p.x<128) {
        float2 q=frac(p/64)*64-32;
        float r=length(q);
        float3 wood=seam(rgb,abs(r-26.37));
        if(r<25) {
            float axis=abs(q.y)<6.95 ? 16 : repeatDist(q.x,8);
            wood=wood*(1-.56*stripe(axis,.39))+float3(.15,.124,.076)*stripe(axis-.8,.34);
            wood=seam(wood,abs(abs(q.y)-6.9));
        }
        return wood;
    }
    return rgb;
}
#elif S3_ART == 3
float3 port(float3 ground,float2 o,float r,float3 brass,float glass) {
    float radius=length(o);
    float k=radius-r;
    float2 direction=o/max(.002,radius);
    float top=saturate(.46-dot(direction,float2(.4,.59)));
    float3 rim=brass*(.5+top*.72);
    float3 material=ground*(1-.6*stripe(k-1.31,.59));
    material=lerp(material,rim,stripe(k,.99));
    material*=1-.66*stripe(k+1.37,.27);
    material+=stripe(k-.41,.19)*.41*top;
    material+=stripe(k+1.8,.33)*.27*(1-top);
    float slant=dot(o,float2(.77,.64));
    float reflection=stripe(slant+2,1.01)+stripe(slant+.13,.25);
    float3 pane=lerp(ground,float3(.065,.12,.14),.31);
    pane+=float3(.2,.22,.19)*reflection;
    return lerp(material,pane,glass*disk(k+2.0));
}
float3 drawMaterial(float3 rgb,float2 p) {
    float3 brass=setting.x<1.5?float3(.81,.64,.32):float3(.79,.62,.31);
    if(p.y>=64 && p.y<160 && p.x<64) {
        float2 door=p-float2(12,94);
        float e=edgeDist(door,float2(40,66));
        if(e<0) return seam(rgb,abs(e)-1.25);
        float2 q=door-float2(20,22);
        float3 wood=rgb;
        if(e>=4.5) {
            float groove=abs(p.y-133.8);
            if(p.y>133.8)groove=min(groove,repeatDist(p.x-19,6.5));
            wood=wood*(1-.52*stripe(groove,.38));
            wood+=float3(.15,.094,.045)*stripe(groove-.63,.21);
        }
        float3 face=seam(wood,e-3.68);
        face+=stripe(e-1.12,.27)*float3(.37,.32,.22);
        face=fastener(face,min(door,float2(40,66)-door)-3.18,1.05,float3(.9,.82,.66));
        face=port(face,q,8.53,brass,1.0);
        float2 knob=p-float2(44,126.73);
        float dist=length(knob);
        face=lerp(face,float3(.15,.13,.12),disk(dist-3.25));
        face=lerp(face,brass*(.84-.2*knob.y),stripe(dist-2.35,.46));
        face+=stripe(dist-1.64,.17)*.36;
        return face;
    }
    if(p.y>=68 && p.y<154 && p.x>=64 && p.x<128) {
        return port(rgb,p-float2(96,112),12.53,brass,1.0);
    }
    if(p.x>=128 && p.y>94 && p.y<130) {
        float2 q=float2(frac(p.x/64)*64-32,p.y-112);
        return port(rgb,q,12.65,brass,0.0);
    }
    if(p.y>192 && p.x<128)return plate(rgb,float2(frac(p.x/64)*64,p.y-192),float2(64,64),5);
    if(p.y<64 && p.x<192) {
        float cell=p.x>=64 && p.x<128?32:(p.x>=128?21.33333:16);
        float2 q=float2(frac((p.x-128)/cell)*cell,p.y);
        float distance=min(q.x,cell-q.x);
        if(cell==32) distance=min(distance,abs(p.y-32));
        return seam(rgb,distance-1);
    }
    return rgb;
}
#endif
float4 main(float2 uv:TEXCOORD0):COLOR0 {
    float4 c=tex2Dlod(layer,float4(uv,0,0));
    float3 paint=drawMaterial(c.rgb,uv*256.0);
    return float4(saturate(lerp(c.rgb,paint,setting.y)),c.a);
}
