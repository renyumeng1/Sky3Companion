// SPDX-License-Identifier: MIT
// Trace continuous separating curves between the colour regions of the
// original frame. All endpoints lie on texel-centre grid edges. Adjacent
// cells share intersections, including the diagonal saddle cases.
#pragma once
#include "sprites.h"

typedef struct { float x,y; } CelPoint;
typedef struct {
    CelPoint a;
    float x,y,inv;
} CelLine;
typedef struct {
    CelLine edges[2];
    int count;
    float strength;
} CelCurve;

static void cel_segment(CelCurve *path,CelPoint first,CelPoint last) {
    CelLine *edge=path->edges+path->count;
    float d;
    edge->a=first;
    edge->x=last.x-first.x;
    edge->y=last.y-first.y;
    d=edge->x*edge->x+edge->y*edge->y;
    if(d<.00001f)return;
    edge->inv=1.f/d;
    ++path->count;
}

static CelCurve cel_curve(float a,float b,float c,float d,float level,float strength) {
    CelCurve r={0};
    CelPoint p[4];
    unsigned k=0;
    r.strength=strength;
    if ((a<level)!=(b<level)) { p[k].x=(level-a)/(b-a);p[k++].y=0.f; }
    if ((b<level)!=(d<level)) { p[k].x=1.f;p[k++].y=(level-b)/(d-b); }
    if ((d<level)!=(c<level)) { p[k].x=(level-c)/(d-c);p[k++].y=1.f; }
    if ((c<level)!=(a<level)) { p[k].x=0.f;p[k++].y=(level-a)/(c-a); }
    if(k==2)cel_segment(&r,p[0],p[1]);
    if(k==4) {
        // Saddle: connect along the dominant diagonal in the bilinear cell.
        if((a-level)*(d-level)>(b-level)*(c-level)) {
            cel_segment(&r,p[0],p[1]);cel_segment(&r,p[2],p[3]);
        } else {
            cel_segment(&r,p[3],p[0]);cel_segment(&r,p[1],p[2]);
        }
    }
    return r;
}
static float cel_stroke(const CelCurve *c,float u,float v,float width) {
    int k;
    float nearest=2.f;
    for(k=0;k<c->count;++k) {
        const CelLine *s=c->edges+k;
        float x=u-s->a.x,y=v-s->a.y;
        float h=sat((x*s->x+y*s->y)*s->inv);
        float dx=x-h*s->x,dy=y-h*s->y;
        float d=dx*dx+dy*dy;
        if(d<nearest)nearest=d;
    }
    return c->strength*sat(1.f-nearest*width);
}

static float cel_value(Colour c) {
    return .27f*c.r+.60f*c.g+.13f*c.b;
}
static float cel_min(float a,float b) {return a<b?a:b;}
static float cel_max(float a,float b) {return a>b?a:b;}

// The darkest existing ink carries eyelashes, seams and weapon outlines.
// Use two fixed-value bands and the silhouette so individual strokes remain
// attached to the art when the actor's head bobs or the camera rotates.
typedef struct { CelCurve silhouette,ink,shade; } CelStrokes;
static void cel_contours(CelStrokes *paths,Colour a,Colour b,Colour c,Colour d) {
    float va=cel_value(a),vb=cel_value(b),vc=cel_value(c),vd=cel_value(d);
    float low=cel_min(cel_min(va,vb),cel_min(vc,vd));
    float high=cel_max(cel_max(va,vb),cel_max(vc,vd));
    float solid=cel_min(cel_min(a.a,b.a),cel_min(c.a,d.a));
    float contrast=sat((high-low-.09f)*3.4f);
    paths->silhouette=cel_curve(a.a,b.a,c.a,d.a,.51f,1.f);
    paths->ink.count=paths->shade.count=0;
    if(solid>=.55f && contrast>0.f) {
        paths->ink=cel_curve(va,vb,vc,vd,.251f,contrast);
        paths->shade=cel_curve(va,vb,vc,vd,.555f,contrast);
    }
}

static void cel_detail(Colour *c,const CelStrokes *s,float x,float y,float amount) {
    float mark=0.f;
    if(s->silhouette.count)mark+=.19f*cel_stroke(&s->silhouette,x,y,4.25f);
    if(s->ink.count)mark+=.18f*cel_stroke(&s->ink,x,y,7.2f);
    if(s->shade.count)mark+=.078f*cel_stroke(&s->shade,x,y,11.2f);
    mark=sat(mark*amount);
    c->r*=1.f-mark;
    c->g*=1.f-mark;
    c->b*=1.f-mark;
}

// Supply hidden RGB to the texture sampler without making a single extra
// pixel opaque. Prevents a black seam when D3D interpolates straight alpha.
static void cel_guard(uint8_t *target,int pitch,int height) {
    int x,y,w=pitch/4;
    for(y=0;y<height;++y) {
        uint32_t *row=(uint32_t *)(target+y*pitch);
        for(x=0;x<w;++x) {
            uint32_t color;
            if(row[x]>>24)continue;
            color=0;
            if(x && row[x-1]>>24)color=row[x-1];
            if(x+1<w && (row[x+1]>>24)>(color>>24))color=row[x+1];
            if(y && (row[x-w]>>24)>(color>>24))color=row[x-w];
            if(y+1<height && (row[x+w]>>24)>(color>>24))color=row[x+w];
            row[x]=color&0x00ffffff;
        }
    }
}
