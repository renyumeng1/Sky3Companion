// SPDX-License-Identifier: MIT
// Restore the game's original A4R4G4B4 character samples before projecting
// the billboard. No framebuffer, HUD, archive writes, or saved character art.
#pragma once
#include <math.h>
#include <stdint.h>
#include <string.h>
#include <xmmintrin.h>
#include "anime4k.h"

#define S3_SIDE 256
#define S3_PADDING 7
#define S3_TILE (S3_SIDE * 2 + S3_PADDING * 2)
typedef struct { float r, g, b, a; } Colour;
typedef struct { int left, top, right, bottom; } Bounds;
typedef struct {
    Colour input[S3_TILE * S3_TILE];
    Colour middle[S3_SIDE * S3_SIDE * 4];
    __m128 work[2][S3_TILE * S3_TILE];
} Filter;

static int bounds(const uint16_t *texels, Bounds *area) {
    int x, y, count = 0;
    area->left = area->top = S3_SIDE;
    area->right = area->bottom = 0;
    for (y = 0; y < S3_SIDE; ++y) {
        for (x = 0; x < S3_SIDE; ++x) {
            if ((texels[y * S3_SIDE + x] & 0xf000) == 0) continue;
            if (x < area->left) area->left = x;
            if (y < area->top) area->top = y;
            if (x >= area->right) area->right = x + 1;
            if (y >= area->bottom) area->bottom = y + 1;
            ++count;
        }
    }
    return count;
}

static Colour unpack_colour(unsigned raw) {
    const float unit = 1.f / 15.f;
    Colour value = {
        (float)((raw >> 8) & 15) * unit, (float)((raw >> 4) & 15) * unit,
        (float)(raw & 15) * unit, (float)((raw >> 12) & 15) * unit
    };
    return value;
}

static float sat(float v) { return v < 0.f ? 0.f : (v > 1.f ? 1.f : v); }

static uint32_t argb(Colour c) {
    uint32_t a = (uint32_t)(sat(c.a) * 255.f + 0.5f);
    uint32_t r = (uint32_t)(sat(c.r) * 255.f + 0.5f);
    uint32_t g = (uint32_t)(sat(c.g) * 255.f + 0.5f);
    uint32_t b = (uint32_t)(sat(c.b) * 255.f + 0.5f);
    return (a << 24) | (r << 16) | (g << 8) | b;
}

static __forceinline __m128 mix4(__m128 sum, const float m[4][4], __m128 v) {
    sum = _mm_add_ps(sum, _mm_mul_ps(_mm_loadu_ps(m[0]), _mm_shuffle_ps(v, v, 0)));
    sum = _mm_add_ps(sum, _mm_mul_ps(_mm_loadu_ps(m[1]), _mm_shuffle_ps(v, v, 85)));
    sum = _mm_add_ps(sum, _mm_mul_ps(_mm_loadu_ps(m[2]), _mm_shuffle_ps(v, v, 170)));
    return _mm_add_ps(sum, _mm_mul_ps(_mm_loadu_ps(m[3]), _mm_shuffle_ps(v, v, 255)));
}

// SSE implementation of Anime4K v3.2 x2 S. The model predicts luminance
// residuals for the four subpixels. Alpha is reconstructed separately.
static void convolution(Filter *filter, int w, int h) {
    int layer, y, x, j, k;
    for (layer = 0; layer < 4; ++layer) {
        const __m128 *prev = filter->work[1 - (layer & 1)];
        __m128 *out = filter->work[layer & 1];
        const __m128 bias = _mm_loadu_ps(s3_bias[layer]);
        const __m128 zero = _mm_setzero_ps();
        for (y = 1 + layer; y < h - layer - 1; ++y) {
            for (x = 1 + layer; x < w - layer - 1; ++x) {
                const int p = y * w + x;
                __m128 value = bias;
                int tap = 0;
                for (j = -1; j <= 1; ++j) {
                    for (k = -1; k <= 1; ++k, ++tap) {
                        int index = p + j * w + k;
                        if (layer == 0) {
                            value = mix4(value, s3_filter[0][tap],
                                         _mm_loadu_ps(&filter->input[index].r));
                        } else {
                            __m128 v = prev[index];
                            value = mix4(value, s3_filter[layer * 2 - 1][tap], _mm_max_ps(zero,v));
                            value = mix4(value, s3_filter[layer * 2][tap],
                                         _mm_max_ps(zero,_mm_sub_ps(zero,v)));
                        }
                    }
                }
                out[p] = value;
            }
        }
    }
}

static void fill_edge(Colour *p, int stride) {
    int j, k;
    Colour sum = {0};
    for (j = -1; j <= 1; ++j) {
        for (k = -1; k <= 1; ++k) {
            Colour s = p[j * stride + k];
            sum.r += s.r * s.a;
            sum.g += s.g * s.a;
            sum.b += s.b * s.a;
            sum.a += s.a;
        }
    }
    if (sum.a > 0.f) {
        p->r = sum.r / sum.a;
        p->g = sum.g / sum.a;
        p->b = sum.b / sum.a;
    }
}

static Colour subpixel(Colour c, Colour x, Colour y, Colour xy, float difference, float amount) {
    Colour out;
    float a = (9*c.a + 3*(x.a + y.a) + xy.a) / 16.f;
    float delta = difference * amount * sat(1.75f * a);
    if (delta > 0.26f) delta = 0.26f;
    if (delta < -0.26f) delta = -0.26f;
    out.r = (9*c.r + 3*(x.r + y.r) + xy.r) / 16.f + delta;
    out.g = (9*c.g + 3*(x.g + y.g) + xy.g) / 16.f + delta;
    out.b = (9*c.b + 3*(x.b + y.b) + xy.b) / 16.f + delta;
    out.a = a + 0.65f * a * (1.f - a) * (2.f * a - 1.f);
    return out;
}

// A slanted silhouette can cross a corner even when both adjacent
// low-resolution texels are clear. Only smooth continuing diagonals;
// retain single-pixel details and straight garment edges.
static float contour(const Colour *p, int dx, int dy, float linear) {
    float c = p->a, x = p[dx].a, y = p[dy].a;
    float same = 1.f - fabsf(x-y);
    float along = 0.5f * (fabsf(p[dx-dy].a-x) + fabsf(p[dy-dx].a-y));
    float stable = 1.f - 0.5f * (fabsf(p[-dx].a-c) + fabsf(p[-dy].a-c));
    float target = 0.5f * (x+y);
    float strength = 0.66f * same * stable * along * fabsf(c-target);
    return linear + strength * (target-linear);
}

static void refine(Filter *filter, const uint16_t *original, Bounds area,
                   uint8_t *pixels, int pitch, float amount, int final, int side, Bounds tile) {
    const int w = area.right - area.left + S3_PADDING * 2;
    const int h = area.bottom - area.top + S3_PADDING * 2;
    int x, y, j, k;
    memset(filter->input, 0, w * h * sizeof(Colour));
    for (y = area.top; y < area.bottom; ++y) {
        for (x = area.left; x < area.right; ++x) {
            const int idx = (y - area.top + S3_PADDING) * w + x - area.left + S3_PADDING;
            filter->input[idx] = original ? unpack_colour(original[y * side + x])
                                          : filter->middle[y * side + x];
        }
    }
    for (y = 1; y < h - 1; ++y) {
        for (x = 1; x < w - 1; ++x) {
            Colour *p = &filter->input[y * w + x];
            if (p->a == 0.f) fill_edge(p, w);
        }
    }
    convolution(filter, w, h);
    for (y = area.top - 1; y <= area.bottom; ++y) {
        if (y < 0 || y >= side) continue;
        for (x = area.left - 1; x <= area.right; ++x) {
            const int i = (y - area.top + S3_PADDING) * w + x - area.left + S3_PADDING;
            const Colour *p = filter->input + i;
            float diff[4];
            if (x < 0 || x >= side) continue;
            _mm_storeu_ps(diff, filter->work[1][i]);
            for (j = 0; j < 2; ++j) {
                int dy = j ? w : -w;
                for (k = 0; k < 2; ++k) {
                    int dx = k ? 1 : -1;
                    Colour out = subpixel(*p, p[dx], p[dy], p[dy+dx], diff[j*2+k], amount);
                    out.a = contour(p,dx,dy,out.a);
                    if (final) {
                        uint32_t *dst = (uint32_t *)(pixels + (2*y+j-tile.top)*pitch);
                        dst[2*x+k-tile.left] = argb(out);
                    } else {
                        out.r = sat(out.r);
                        out.g = sat(out.g);
                        out.b = sat(out.b);
                        filter->middle[(2*y+j)*(2*side)+2*x+k] = out;
                    }
                }
            }
        }
    }
}

static Bounds tile_area(Bounds b, int scale) {
    Bounds t;
    t.left = (b.left > 2 ? b.left - 2 : 0) * scale;
    t.top = (b.top > 2 ? b.top - 2 : 0) * scale;
    t.right = (b.right < S3_SIDE-2 ? b.right + 2 : S3_SIDE) * scale;
    t.bottom = (b.bottom < S3_SIDE-2 ? b.bottom + 2 : S3_SIDE) * scale;
    return t;
}

static void supersample(Filter *filter, const uint16_t *original, Bounds area,
                        uint8_t *pixels, int pitch, float amount, int scale) {
    Bounds tile = tile_area(area,scale);
    refine(filter,original,area,pixels,pitch,amount,scale == 2,S3_SIDE,tile);
    if (scale == 4) {
        area.left = area.left > 0 ? area.left*2-2 : 0;
        area.top = area.top > 0 ? area.top*2-2 : 0;
        area.right = area.right < S3_SIDE ? area.right*2+2 : S3_SIDE*2;
        area.bottom = area.bottom < S3_SIDE ? area.bottom*2+2 : S3_SIDE*2;
        refine(filter,NULL,area,pixels,pitch,amount * 0.75f,1,S3_SIDE*2,tile);
    }
}
