// SPDX-License-Identifier: MIT
// Field/battle cel contours. Coordinates are the game's original texel centres.
// No global palette: different costumes, shadow effects and facial expressions
// keep their own colours. Thin diagonal features stay connected through a cell.
#pragma once
#include "sprites.h"
#include "cel_edges.h"

static unsigned art_key(const uint8_t *p, unsigned count) {
    unsigned i, key = 2166136261u;
    for (i = 0; i < count; ++i) key = (key ^ p[i]) * 16777619u;
    return key;
}

static float cel_distance(Colour a, Colour b) {
    float r = a.r - b.r, g = a.g - b.g, blue = a.b - b.b, alpha = a.a - b.a;
    return (r*r*0.27f + g*g*0.57f + blue*blue*0.16f)*a.a*b.a + alpha*alpha*0.84f;
}

static Colour cel_sample(const uint16_t *src, int x, int y) {
    return unpack_colour((unsigned)x < S3_SIDE && (unsigned)y < S3_SIDE ?
                          src[y*S3_SIDE+x] : 0);
}

// Interpolate along a monotone ramp. At a boundary between two colour
// regions use a narrower Hermite transition, not an unsharp mask.
static float cel_ramp(float t, float edge) {
    float u = sat((t-0.5f)*(1.f+edge*0.82f)+0.5f);
    return t + edge*(u*u*(3.f-2.f*u)-t);
}
static float cel_edge(Colour a, Colour b) {
    return sat(15.f*cel_distance(a,b));
}

// Resolve a point on a colour boundary from its neighbouring samples. Small
// colour changes on either side of a crease retain the original shading.
// The correction is neutral on a linear ramp and never uses transparent RGB.
static Colour cel_crease(const uint16_t *src,int x,int y,float amount) {
    Colour c=cel_sample(src,x,y);
    if(c.a>0.f) {
        Colour l=cel_sample(src,x-1,y),r=cel_sample(src,x+1,y);
        Colour t=cel_sample(src,x,y-1),b=cel_sample(src,x,y+1);
        float m=cel_value(c),vl=cel_value(l),vr=cel_value(r),vt=cel_value(t),vb=cel_value(b);
        float h=(m-vl)*l.a+(m-vr)*r.a;
        float v=(m-vt)*t.a+(m-vb)*b.a;
        float dh=sat(fabsf(h)*2.8f),dv=sat(fabsf(v)*2.8f);
        float diff=amount*(h*(.17f-.087f*dh)+v*(.17f-.087f*dv));
        float delta=cel_min(.089f,cel_max(-.081f,diff));
        c.r=sat(c.r+delta);c.g=sat(c.g+delta);c.b=sat(c.b+delta);
        // Round exterior steps while leaving tip pixels and translucent
        // highlights alone. Interior opacity stays identical.
        if(c.a>.48f) {
            float extent=l.a+r.a+t.a+b.a;
            c.a+=sat(amount)*sat(3.f-extent)*.22f*(extent*.25f-c.a);
        }
    }
    return c;
}

static float cel_crossing(Colour a,Colour b,Colour c,Colour d) {
    float ad=cel_distance(a,d),bc=cel_distance(b,c);
    return (bc-ad)/(ad+bc+.012f);
}

static void trace_cel(const uint16_t *src, Bounds region, uint8_t *pixels,
                      int pitch, float amount, int step) {
    const Bounds tile = tile_area(region,step);
    const float inv = 1.f / step;
    int x,y,s,t;
    Colour rows[2][S3_SIDE+2];
    for(x=region.left-1;x<=region.right;++x)
        rows[0][x+1]=cel_crease(src,x,region.top-1,amount);
    for (y=region.top-1; y<region.bottom; ++y) {
        int krow=(y-region.top+1)&1;
        const Colour *upper=rows[krow];
        Colour *lower=rows[1-krow];
        for(x=region.left-1;x<=region.right;++x)
            lower[x+1]=cel_crease(src,x,y+1,amount);
        for (x=region.left-1; x<region.right; ++x) {
            Colour a=upper[x+1], b=upper[x+2];
            Colour c=lower[x+1], d=lower[x+2];
            CelStrokes bands;
            float diag,top,bottom,left,right,ink;
            if (!(a.a+b.a+c.a+d.a)) continue;
            cel_contours(&bands,a,b,c,d);
            // Pick the continuous chord through the four colour regions.
            // The weight vanishes on cell boundaries to avoid seams.
            diag = cel_crossing(a,b,c,d);
            ink = sat(amount);
            top=cel_edge(a,b)*ink;
            bottom=cel_edge(c,d)*ink;
            left=cel_edge(a,c)*ink;
            right=cel_edge(b,d)*ink;
            for (t=0; t<step; ++t) {
                int ty = y*step + step/2 + t;
                uint32_t *dst;
                float v=(t+0.5f)*inv;
                if (ty<tile.top || ty>=tile.bottom) continue;
                dst=(uint32_t *)(pixels+(ty-tile.top)*pitch);
                for (s=0; s<step; ++s) {
                    int tx=x*step+step/2+s;
                    float u=(s+0.5f)*inv;
                    float ex=top+(bottom-top)*v, ey=left+(right-left)*u;
                    float k=ink*.67f*diag*16.f*(1.f-u)*u*(1.f-v)*v;
                    float curve=0.81f-.37f*fabsf(diag);
                    float hx=cel_ramp(u,ex*curve), hy=cel_ramp(v,ey*curve);
                    float w0=(1.f-hx)*(1.f-hy), w1=hx*(1.f-hy);
                    float w2=(1.f-hx)*hy, w3=hx*hy;
                    float af,rinv;
                    Colour out;
                    if (tx<tile.left || tx>=tile.right) continue;
                    if (k>0.f) {
                        float q1=k*w1, q2=k*w2;
                        float along=0.5f*(u+v);
                        w0+=(q1+q2)*(1.f-along);
                        w3+=(q1+q2)*along;
                        w1-=q1; w2-=q2;
                    } else {
                        float q0=-k*w0, q3=-k*w3;
                        float along=0.5f*(1.f-u+v);
                        w1+=(q0+q3)*(1.f-along);
                        w2+=(q0+q3)*along;
                        w0-=q0; w3-=q3;
                    }
                    w0*=a.a; w1*=b.a; w2*=c.a; w3*=d.a;
                    af=w0+w1+w2+w3;
                    if (af<0.0001f) continue;
                    rinv=1.f/af;
                    out.r=(a.r*w0+b.r*w1+c.r*w2+d.r*w3)*rinv;
                    out.g=(a.g*w0+b.g*w1+c.g*w2+d.g*w3)*rinv;
                    out.b=(a.b*w0+b.b*w1+c.b*w2+d.b*w3)*rinv;
                    out.a=af;
                    if(bands.silhouette.count) {
                        float linear=(1-v)*((1-u)*a.a+u*b.a)+v*((1-u)*c.a+u*d.a);
                        out.a=af*.28f+linear*.72f;
                    }
                    cel_detail(&out,&bands,u,v,amount);
                    dst[tx-tile.left]=argb(out);
                }
            }
        }
    }
}
