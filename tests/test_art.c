// SPDX-License-Identifier: MIT
// Tests for the in-game geometry. No game installation, user profile, image
// assets or visible windows required. The optional --samples mode accepts
// unmodified 256x256 frames through a binary pipe and emits numbers only.
#define WIN32_LEAN_AND_MEAN
#include <windows.h>
#include <stdio.h>
#include <stdlib.h>
#include <assert.h>
#include <io.h>
#include <fcntl.h>
#include "../native/contours.h"

static uint16_t frame_data[S3_SIDE*S3_SIDE];
static uint8_t safe[64+1024*1024+64];

static void run_frame(int id,Bounds box,int factor,int report) {
    Bounds b=tile_area(box,factor);
    int pitch=(b.right-b.left)*4;
    int bytes=pitch*(b.bottom-b.top);
    uint8_t *target=safe+64;
    int x,y,k,pixels=0,common=0,source=0,min_y=1024,max_y=0,min_x=1024,max_x=0;
    LARGE_INTEGER start,stop,freq;
    assert(bytes>0 && bytes<=1024*1024);
    memset(safe,0xcd,bytes+128);
    memset(target,0,bytes);
    QueryPerformanceFrequency(&freq);
    QueryPerformanceCounter(&start);
    trace_cel(frame_data,box,target,pitch,1.f,factor);
    cel_guard(target,pitch,b.bottom-b.top);
    QueryPerformanceCounter(&stop);
    for(k=0;k<64;++k)assert(safe[k]==0xcd && target[bytes+k]==0xcd);
    for(y=b.top;y<b.bottom;++y) {
        for(x=b.left;x<b.right;++x) {
            int old=frame_data[y/factor*S3_SIDE+x/factor]>>12;
            int actual=target[(y-b.top)*pitch+4*(x-b.left)+3];
            source+=old>=8;
            if(actual<128)continue;
            if(y<min_y)min_y=y;
            if(y>max_y)max_y=y;
            if(x<min_x)min_x=x;
            if(x>max_x)max_x=x;
            ++pixels;common+=old>=8;
        }
    }
    if(!report) {
        assert(pixels>=source*98/100 && pixels<=source*102/100);
        assert(common>=source*97/100);
    }
    if(report)printf("%d %d %d %d %d %d %d %d %d %d %.3f\n",id,factor,pixels,common,source,
        min_y,max_y,min_x,max_x,box.bottom,
        1000.0*(double)(stop.QuadPart-start.QuadPart)/(double)freq.QuadPart);
}

// A one-texel strand against fully transparent pixels. Some older game
// textures leave arbitrary RGB there. It must not tint hair or clothes.
static void test_strand(int step) {
    uint32_t clear[64*64]={0},dirty[64*64]={0};
    Bounds b,tile;
    int i,pitch,height,w,pass,soft=0,hidden=0;
    for(pass=0;pass<2;++pass) {
        uint32_t *dst=pass?dirty:clear;
        for(i=0;i<S3_SIDE*S3_SIDE;++i)frame_data[i]=pass?0x0f0f:0;
        for(i=0;i<12;++i)frame_data[(84+i)*S3_SIDE+92+i]=0xf0f0;
        assert(bounds(frame_data,&b)==12);
        tile=tile_area(b,step);
        w=tile.right-tile.left;
        pitch=w*4;
        height=tile.bottom-tile.top;
        assert(w==16*step && height==w);
        trace_cel(frame_data,b,(uint8_t*)dst,pitch,1.f,step);
        cel_guard((uint8_t*)dst,pitch,height);
        for(i=2*step+step/2;i<14*step-step/2;++i)
            assert((dst[i*w+i]>>24)>110);
        for(i=0;i<w*height;++i) {
            unsigned a=dst[i]>>24;
            assert(!(dst[i]&0x00ff00ff));
            if(a>0 && a<255)++soft;
            if(!a && dst[i])++hidden;
        }
    }
    assert(soft>0 && hidden>0);
    assert(!memcmp(clear,dirty,sizeof(clear)));
}

static void test_paths(void) {
    int k,i,step;
    CelCurve saddle=cel_curve(1.f,0,0,1.f,.51f,1.f);
    CelCurve line=cel_curve(.3f,.7f,.3f,.7f,.5f,1.f);
    assert(saddle.count==2 && line.count==1);
    assert(cel_stroke(&line,.5f,.25f,8.f)>.999f);
    assert(cel_stroke(&line,0.f,.25f,8.f)<.001f);
    for(step=2;step<=4;step+=2) {
        test_strand(step);
        for(k=0;k<4;++k) {
            Bounds b;
            int left=k&1?237:0,top=k&2?236:0;
            memset(frame_data,0,sizeof(frame_data));
            for(i=0;i<20;++i) {
                int j;
                for(j=0;j<19;++j)
                    frame_data[(top+i)*S3_SIDE+left+j]=j<=i?0xf235:0xffc6;
            }
            assert(bounds(frame_data,&b)==380);
            run_frame(-1,b,step,0);
        }
    }
    assert(art_key((const uint8_t*)frame_data,sizeof(frame_data))!=0);
    puts("Original cel contours: both scales, crop, coverage, strands, hidden RGB and guards passed");
}
int main(int argc,char **argv) {
    if(argc==2 && !strcmp(argv[1],"--samples")) {
        int n=0;
        _setmode(_fileno(stdin),_O_BINARY);
        while(fread(frame_data,sizeof(frame_data),1,stdin)==1) {
            Bounds b;
            int id=n;
            if(bounds(frame_data,&b)<16) {
                ++n;
                puts("original");
                continue;
            }
            run_frame(id,b,(b.right-b.left+4)*(b.bottom-b.top+4)>16384?2:4,1);
            ++n;
        }
        assert(n>0);
    } else test_paths();
    return 0;
}
