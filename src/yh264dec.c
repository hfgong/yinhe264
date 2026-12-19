/* SPDX-License-Identifier: LGPL-2.1-or-later
 * Copyright (C) 2026 hfgong
 *
 * yh264dec — decoder for YINHEBMW ".264" DVR recordings (2007-era Yinhe capture cards).
 * Reverse-engineered format; see NOTES.md for how it was found.  Writes Y4M (yuv420p, 352x288, 25 fps) to stdout.
 *
 * usage: yh264dec [-a audio.alaw] [-s] file.264 > out.y4m
 *   -a  write raw G.711 A-law audio chunks to a file
 *   -s  statistics only (no video output)
 *   -v  per-frame diagnostics on stderr; env YHDBG=<frame index> traces MB start bit positions of that frame
 *
 * Bitstream summary (a vendor variant of H.263 / MPEG-4 Part 2, 352x288, 396 macroblocks per frame):
 *   frame    = 5-bit quantiser, then 396 macroblocks in raster order
 *   I-frame  = per MB: chroma-type VLC (T_IMBTYPE), H.263 CBPY, then 6 intra blocks
 *   P-frame  = per MB: skip bit ('1' = copy from previous frame); else type VLC (T_PTYPE) giving
 *              inter/intra + which chroma blocks are coded
 *   intra block = MPEG-4 DC-size VLC, 1 AC-prediction bit (per block, not per MB as in MPEG-4), DC diff,
 *                 MPEG-4 intra TCOEF; MPEG-4 DC/AC prediction; H.263 dequantisation
 *   inter MB    = inverted CBPY, one MV difference pair (H.263 table + 1 extra precision bit),
 *                 median MV prediction, half-pel bilinear MC, H.263 inter TCOEF with MPEG-4 escapes
 */
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <stdint.h>
#include <math.h>
#include "tables.h"

#define W 352
#define H 288
#define MBW 22
#define MBH 18
#define NMB (MBW * MBH)

/* ---------------- VLC lookup ---------------- */
typedef struct { int maxlen; int16_t *len; int32_t *val; } Vlc;

static void vlc_build(Vlc *v, const VlcEntry *e, int n) {
    int m = 0;
    for (int i = 0; i < n; i++) if (e[i].len > m) m = e[i].len;
    v->maxlen = m;
    v->len = calloc((size_t)1 << m, sizeof(int16_t));
    v->val = calloc((size_t)1 << m, sizeof(int32_t));
    for (int i = 0; i < n; i++) {
        int sh = m - e[i].len;
        uint32_t base = e[i].code << sh;
        for (uint32_t k = 0; k < (1u << sh); k++) { v->len[base + k] = (int16_t)e[i].len; v->val[base + k] = e[i].val; }
    }
}

/* ---------------- bit reader (MSB first; reads past the end return zeros and set err) ---------------- */
typedef struct { const uint8_t *buf; long nbits; long pos; int err; } Bits;

static inline uint32_t peek(Bits *b, int n) {
    uint32_t r = 0;
    for (int i = 0; i < n; i++) {
        long p = b->pos + i;
        int bit = p < b->nbits ? (b->buf[p >> 3] >> (7 - (p & 7))) & 1 : 0;
        r = (r << 1) | (uint32_t)bit;
    }
    return r;
}
static inline uint32_t getb(Bits *b, int n) { uint32_t r = peek(b, n); b->pos += n; if (b->pos > b->nbits + 32) b->err = 1; return r; }
static inline int get_vlc(Bits *b, const Vlc *v, int *val) {
    uint32_t c = peek(b, v->maxlen);
    int l = v->len[c];
    if (!l) { b->err = 1; return 0; }
    b->pos += l; *val = v->val[c];
    if (b->pos > b->nbits + 32) b->err = 1;
    return 1;
}

static Vlc V_CBPY, V_MVT, V_IMB, V_DCS, V_PTYPE, V_INTER, V_INTRA;

/* ---------------- DCT ---------------- */
static double Cm[8][8];
static void idct_init(void) {
    for (int k = 0; k < 8; k++) for (int n = 0; n < 8; n++)
        Cm[k][n] = (k == 0 ? sqrt(1.0 / 8) : sqrt(2.0 / 8)) * cos((2 * n + 1) * k * M_PI / 16);
}
static void idct8(const int F[64], double out[64]) {          /* out = C^T F C */
    double t[64];
    for (int i = 0; i < 8; i++) for (int j = 0; j < 8; j++) {
        double s = 0; for (int k = 0; k < 8; k++) s += Cm[k][i] * F[k * 8 + j]; t[i * 8 + j] = s;
    }
    for (int i = 0; i < 8; i++) for (int j = 0; j < 8; j++) {
        double s = 0; for (int k = 0; k < 8; k++) s += t[i * 8 + k] * Cm[k][j]; out[i * 8 + j] = s;
    }
}
static inline uint8_t clip8(double v) { long r = lround(v); return r < 0 ? 0 : r > 255 ? 255 : (uint8_t)r; }

/* H.263 inverse quantisation: |F| = (2|l|+1)*qp, minus 1 when qp is even */
static int deq(int l, int qp) {
    if (!l) return 0;
    int a = (2 * abs(l) + 1) * qp - (1 - qp % 2);
    return l > 0 ? a : -a;
}
/* MPEG-4 intra DC scaler as a function of qp */
static int dcscale(int qp, int luma) {
    if (luma) return qp < 5 ? 8 : (qp < 9 ? 2 * qp : (qp < 25 ? qp + 8 : 2 * qp - 16));
    return qp < 5 ? 8 : (qp < 25 ? (qp + 13) / 2 : qp - 6);
}

/* ---------------- coefficient parsing ---------------- */
typedef struct { int n; int run[64]; int lev[64]; } Coefs;

/* Read (last, run, level) events until 'last'. Escapes follow MPEG-4: '0' = level offset, '10' = run offset,
 * '11' = fixed-length 1+6+1+12+1 bits. sym < 0 in the table marks the escape code. */
static int read_coefs(Bits *b, const Vlc *v, const uint8_t maxlev[2][64], const uint8_t maxrun[2][128], Coefs *c) {
    c->n = 0;
    for (;;) {
        int sym, last, run, lev;
        if (!get_vlc(b, v, &sym)) return 0;
        if (sym < 0) {                                   /* MPEG-4 escape */
            if (peek(b, 1) == 0 || peek(b, 2) == 2) {
                int typ = peek(b, 1) == 0 ? 1 : 2; b->pos += typ;
                if (!get_vlc(b, v, &sym) || sym < 0) { b->err = 1; return 0; }
                last = sym >> 14; run = (sym >> 7) & 63; lev = sym & 127;
                if (typ == 1) lev += maxlev[last][run];
                else run += maxrun[last][lev > 127 ? 127 : lev] + 1;
                if (getb(b, 1)) lev = -lev;
            } else {
                b->pos += 2; last = (int)getb(b, 1); run = (int)getb(b, 6); getb(b, 1);
                lev = (int)getb(b, 12); getb(b, 1); if (lev >= 2048) lev -= 4096;
            }
        } else {
            last = sym >> 14; run = (sym >> 7) & 63; lev = sym & 127;
            if (getb(b, 1)) lev = -lev;
        }
        if (c->n < 64) { c->run[c->n] = run; c->lev[c->n] = lev; c->n++; }
        if (last) return 1;
        if (c->n >= 64 || b->err) { b->err = 1; return 0; }
    }
}

/* DC size VLC, then the vendor's per-block AC-prediction flag, then the DC difference (+ marker bit if size > 8) */
static int read_dc(Bits *b, int *diff, int *ap) {
    int n; if (!get_vlc(b, &V_DCS, &n)) return 0;
    *ap = (int)getb(b, 1);
    if (n == 0) { *diff = 0; return 1; }
    uint32_t u = getb(b, n);
    *diff = (u >> (n - 1)) & 1 ? (int)u : (int)u - ((1 << n) - 1);
    if (n > 8) getb(b, 1);
    return 1;
}

/* ---------------- frame state ---------------- */
typedef struct { uint8_t Y[H][W], U[H / 2][W / 2], V[H / 2][W / 2]; } Pic;

/* intra predictor state: DC level + quantised first row/col per 8x8 block, per plane */
typedef struct { int valid; int lv; int row[8], col[8]; } IBlk;
static IBlk IY[MBH * 2][MBW * 2], IU[MBH][MBW], IV[MBH][MBW];

static void intra_reset(void) { memset(IY, 0, sizeof IY); memset(IU, 0, sizeof IU); memset(IV, 0, sizeof IV); }

static IBlk *iblk(int pl, int bx, int by) {
    if (bx < 0 || by < 0) return NULL;
    if (pl == 0) return (bx < MBW * 2 && by < MBH * 2 && IY[by][bx].valid) ? &IY[by][bx] : NULL;
    IBlk (*T)[MBW] = pl == 1 ? IU : IV;
    return (bx < MBW && by < MBH && T[by][bx].valid) ? &T[by][bx] : NULL;
}

/* decode one intra 8x8 block (keyframe syntax), write pixels into dst (stride) */
static int intra_block(Bits *b, int coded, int qp, int pl, int bx, int by, uint8_t *dst, int stride) {
    int diff, ap; Coefs c; c.n = 0;
    if (!read_dc(b, &diff, &ap)) return 0;
    if (coded && !read_coefs(b, &V_INTRA, INTRA_maxlev, INTRA_maxrun, &c)) return 0;
    int sc = dcscale(qp, pl == 0), DEF = (1024 + sc / 2) / sc;
    IBlk *A = iblk(pl, bx - 1, by), *B = iblk(pl, bx - 1, by - 1), *C = iblk(pl, bx, by - 1);
    int a = A ? A->lv : DEF, bb = B ? B->lv : DEF, cc = C ? C->lv : DEF;
    /* MPEG-4 DC prediction: predict from the left block if the vertical gradient is larger, else from above.
     * Only intra blocks of the current frame count as neighbours; others use the default level DEF. */
    int left = !(abs(a - bb) < abs(bb - cc));
    int lv = (left ? a : cc) + diff;
    const uint8_t *scan = ap ? (left ? SCAN_AV : SCAN_AH) : SCAN_ZZ;
    int Fq[64] = {0}, pos = 0;
    for (int i = 0; i < c.n; i++) { pos += c.run[i] + 1; if (pos < 64) Fq[scan[pos]] = c.lev[i]; }
    if (ap) {
        IBlk *nb = left ? A : C;
        if (nb) { if (left) for (int k = 1; k < 8; k++) Fq[k * 8] += nb->col[k]; else for (int k = 1; k < 8; k++) Fq[k] += nb->row[k]; }
    }
    IBlk *me = pl == 0 ? &IY[by][bx] : (pl == 1 ? &IU[by][bx] : &IV[by][bx]);
    me->valid = 1; me->lv = lv;
    for (int k = 0; k < 8; k++) { me->row[k] = Fq[k]; me->col[k] = Fq[k * 8]; }
    int F[64]; for (int k = 0; k < 64; k++) F[k] = deq(Fq[k], qp);
    F[0] = lv * sc;
    double o[64]; idct8(F, o);
    for (int y = 0; y < 8; y++) for (int x = 0; x < 8; x++) dst[y * stride + x] = clip8(o[y * 8 + x]);
    return 1;
}

static int intra_mb(Bits *b, int cbpc, int qp, int mx, int my, Pic *P) {
    int y; if (!get_vlc(b, &V_CBPY, &y)) return 0;
    for (int k = 0; k < 6; k++) {
        int coded = k < 4 ? (y >> (3 - k)) & 1 : (cbpc >> (k - 4)) & 1;
        if (k < 4) {
            int bx = mx * 2 + (k & 1), by = my * 2 + (k >> 1);
            if (!intra_block(b, coded, qp, 0, bx, by, &P->Y[by * 8][bx * 8], W)) return 0;
        } else if (k == 4) { if (!intra_block(b, coded, qp, 1, mx, my, &P->U[my * 8][mx * 8], W / 2)) return 0; }
        else { if (!intra_block(b, coded, qp, 2, mx, my, &P->V[my * 8][mx * 8], W / 2)) return 0; }
    }
    return 1;
}

static int decode_I(Bits *b, Pic *P) {
    int qp = (int)getb(b, 5);
    intra_reset();
    for (int m = 0; m < NMB; m++) {
        int cbpc; if (!get_vlc(b, &V_IMB, &cbpc)) return m;
        if (!intra_mb(b, cbpc, qp, m % MBW, m / MBW, P)) return m;
        if (b->err) return m;
    }
    return NMB;
}

/* ---------------- P frames ---------------- */
/* MV difference in half-pel units: H.263 MVD table index t, sign bit, then one residual bit (as with f_code 2) */
static int mvd(Bits *b, int *v) {
    int t; if (!get_vlc(b, &V_MVT, &t)) return 0;
    if (!t) { *v = 0; return 1; }
    int sg = (int)getb(b, 1), r = (int)getb(b, 1);
    int a = ((t - 1) << 1) + r + 1;
    *v = sg ? -a : a; return 1;
}
static int med3(int a, int b, int c) { return a > b ? (b > c ? b : (a > c ? c : a)) : (a > c ? a : (b > c ? c : b)); }
/* chroma MV from luma MV (half the vector, rounding toward the odd half-pel position) */
static int cmv(int v) { int a = abs(v); int c = (a >> 1) | (a & 1); return v < 0 ? -c : c; }
/* MV range wraps into [-32, 31] half-pels */
static int wrap(int v) { return ((v + 32) % 64 + 64) % 64 - 32; }

static void mc_block(const uint8_t *ref, int stride, int pw, int ph, int x, int y, int mvx, int mvy, int size, int out[]) {
    int fx = x * 2 + mvx, fy = y * 2 + mvy;
    int ix = fx >> 1, iy = fy >> 1, hx = fx & 1, hy = fy & 1;   /* arithmetic shift = floor */
    for (int j = 0; j < size; j++) for (int i = 0; i < size; i++) {
        int x0 = ix + i, y0 = iy + j, x1 = x0 + 1, y1 = y0 + 1;
#define CL(v, m) ((v) < 0 ? 0 : (v) > (m) - 1 ? (m) - 1 : (v))
        int a = ref[CL(y0, ph) * stride + CL(x0, pw)], bq = ref[CL(y0, ph) * stride + CL(x1, pw)];
        int c = ref[CL(y1, ph) * stride + CL(x0, pw)], d = ref[CL(y1, ph) * stride + CL(x1, pw)];
        int v = (hx && hy) ? (a + bq + c + d + 2) >> 2 : hx ? (a + bq + 1) >> 1 : hy ? (a + c + 1) >> 1 : a;
        out[j * size + i] = v;
    }
}

static void add_residual(int pred[], int size, int off_x, int off_y, const Coefs *c, int qp) {
    int F[64] = {0}, pos = -1;
    for (int i = 0; i < c->n; i++) { pos += c->run[i] + 1; if (pos > 63) break; F[SCAN_ZZ[pos]] = deq(c->lev[i], qp); }
    double o[64]; idct8(F, o);
    for (int y = 0; y < 8; y++) for (int x = 0; x < 8; x++) pred[(off_y + y) * size + off_x + x] += (int)lround(o[y * 8 + x]);
}

static int dbg_mb = 0;
static int decode_P(Bits *b, const Pic *R, Pic *P) {
    int qp = (int)getb(b, 5);
    static int MVX[NMB], MVY[NMB];
    intra_reset();
    memcpy(P, R, sizeof *P);
    for (int m = 0; m < NMB; m++) {
        int mx = m % MBW, my = m / MBW;
        MVX[m] = MVY[m] = 0;
        if (dbg_mb && peek(b, 1) == 0) fprintf(stderr, "MB %d %ld\n", m, b->pos);
        if (getb(b, 1)) continue;                              /* skipped: copy */
        int t; if (!get_vlc(b, &V_PTYPE, &t)) return m;
        int kind = t >> 2, cbpc = t & 3;
        if (kind == 2) {                                        /* intra MB, keyframe block syntax */
            if (!intra_mb(b, cbpc, qp, mx, my, P)) return m;
            continue;
        }
        int y; if (!get_vlc(b, &V_CBPY, &y)) return m;
        y ^= 15;
        /* kind 1 (inter + 2-bit DQUANT) is kept for completeness; the final type table never produces it */
        if (kind == 1) { static const int dq[4] = {-1, -2, 1, 2}; qp += dq[getb(b, 2)]; if (qp < 1) qp = 1; if (qp > 31) qp = 31; }
        int dx, dy; if (!mvd(b, &dx) || !mvd(b, &dy)) return m;
        int ax = 0, ay = 0, bx = 0, by = 0, cx = 0, cy = 0, px, py;
        if (mx > 0) { ax = MVX[m - 1]; ay = MVY[m - 1]; }
        if (my == 0) { px = ax; py = ay; }
        else {
            bx = MVX[m - MBW]; by = MVY[m - MBW];
            if (mx < MBW - 1) { cx = MVX[m - MBW + 1]; cy = MVY[m - MBW + 1]; }
            px = med3(ax, bx, cx); py = med3(ay, by, cy);
        }
        int mvx = wrap(px + dx), mvy = wrap(py + dy);
        MVX[m] = mvx; MVY[m] = mvy;
        Coefs c[6];
        for (int k = 0; k < 6; k++) {
            int coded = k < 4 ? (y >> (3 - k)) & 1 : (cbpc >> (k - 4)) & 1;
            c[k].n = 0;
            if (coded && !read_coefs(b, &V_INTER, INTER_maxlev, INTER_maxrun, &c[k])) return m;
        }
        if (b->err) return m;
        int pred[256];
        mc_block(&R->Y[0][0], W, W, H, mx * 16, my * 16, mvx, mvy, 16, pred);
        for (int k = 0; k < 4; k++) if (c[k].n) add_residual(pred, 16, (k & 1) * 8, (k >> 1) * 8, &c[k], qp);
        for (int j = 0; j < 16; j++) for (int i = 0; i < 16; i++) P->Y[my * 16 + j][mx * 16 + i] = clip8(pred[j * 16 + i]);
        for (int pl = 0; pl < 2; pl++) {
            int pc[64]; const uint8_t *rp = pl ? &R->V[0][0] : &R->U[0][0];
            mc_block(rp, W / 2, W / 2, H / 2, mx * 8, my * 8, cmv(mvx), cmv(mvy), 8, pc);
            if (c[4 + pl].n) add_residual(pc, 8, 0, 0, &c[4 + pl], qp);
            uint8_t (*D)[W / 2] = pl ? P->V : P->U;
            for (int j = 0; j < 8; j++) for (int i = 0; i < 8; i++) D[my * 8 + j][mx * 8 + i] = clip8(pc[j * 8 + i]);
        }
    }
    return NMB;
}

/* ---------------- container ----------------
 * 64-byte file header starting with "YINHEBMW", then AVI-like chunks:
 *   "00dc" u32 u32(counter) u32(len) payload[len]   video; payload u32 = len+1 for a keyframe, len+3 for a P-frame,
 *                                                   followed by the bitstream stored as byte-swapped 32-bit words
 *   "00db" u32(len) data[len]                       8 kHz G.711 A-law audio
 */
static uint32_t rd32(const uint8_t *p) { return p[0] | p[1] << 8 | p[2] << 16 | (uint32_t)p[3] << 24; }

int main(int argc, char **argv) {
    const char *apath = NULL, *in = NULL; int stats_only = 0, verbose = 0;
    for (int i = 1; i < argc; i++) {
        if (!strcmp(argv[i], "-a") && i + 1 < argc) apath = argv[++i];
        else if (!strcmp(argv[i], "-s")) stats_only = 1;
        else if (!strcmp(argv[i], "-v")) verbose = 1;
        else in = argv[i];
    }
    if (!in) { fprintf(stderr, "usage: %s [-a audio.alaw] [-s] file.264 > out.y4m\n", argv[0]); return 2; }
    FILE *f = fopen(in, "rb"); if (!f) { perror(in); return 1; }
    fseek(f, 0, SEEK_END); long n = ftell(f); fseek(f, 0, SEEK_SET);
    uint8_t *d = malloc((size_t)n); if (fread(d, 1, (size_t)n, f) != (size_t)n) { perror("read"); return 1; } fclose(f);
    if (n < 64 || memcmp(d, "YINHEBMW", 8) != 0) fprintf(stderr, "warning: YINHEBMW signature missing\n");

    vlc_build(&V_CBPY, T_CBPY, T_CBPY_N); vlc_build(&V_MVT, T_MVT, T_MVT_N); vlc_build(&V_IMB, T_IMBTYPE, T_IMBTYPE_N);
    vlc_build(&V_DCS, T_DCSIZE, T_DCSIZE_N); vlc_build(&V_PTYPE, T_PTYPE, T_PTYPE_N);
    vlc_build(&V_INTER, T_INTER, T_INTER_N); vlc_build(&V_INTRA, T_INTRA, T_INTRA_N);
    idct_init();

    FILE *af = apath ? fopen(apath, "wb") : NULL;
    if (!stats_only) printf("YUV4MPEG2 W%d H%d F25:1 Ip A1:1 C420jpeg\n", W, H);
    static Pic cur, ref, tmp; int have_ref = 0;
    memset(&ref, 0, sizeof ref); memset(ref.U, 128, sizeof ref.U); memset(ref.V, 128, sizeof ref.V);
    long nI = 0, nP = 0, badI = 0, badP = 0, nA = 0, nOut = 0;
    static uint8_t sw[1 << 20];
    long p = 64;
    while (p + 8 <= n) {
        if (!memcmp(d + p, "00dc", 4) && p + 16 <= n) {
            uint32_t ln = rd32(d + p + 12);
            if (p + 16 + (long)ln > n || ln < 8 || ln > sizeof sw) break;
            const uint8_t *pl = d + p + 16;
            uint32_t il = rd32(pl);
            int key = il == ln + 1;
            long bl = ln - 4, wl = (bl + 3) & ~3L;
            memset(sw, 0, (size_t)wl);
            for (long j = 0; j < bl; j++) sw[(j & ~3L) + 3 - (j & 3)] = pl[4 + j];   /* undo the 32-bit word swap */
            /* L = position just after the last 1 bit: a valid frame ends there (allowing up to 3 stuffing bits) */
            long nb = wl * 8, last = nb - 1;
            while (last >= 0 && !((sw[last >> 3] >> (7 - (last & 7))) & 1)) last--;
            long L = last + 1;
            Bits b = {sw, nb, 0, 0};
            int got, ok;
            if (key) { got = decode_I(&b, &cur); ok = got == NMB && !b.err; nI++; if (!ok) badI++; }
            else {
                if (!have_ref) { p += 16 + ln; continue; }
                dbg_mb = getenv("YHDBG") && atol(getenv("YHDBG")) == nI + nP;
                got = decode_P(&b, &ref, &cur); ok = got == NMB && !b.err && b.pos >= L && b.pos - L <= 3; nP++; if (!ok) badP++;
            }
            if (verbose) fprintf(stderr, "frame %ld %c got %d pos %ld L %ld err %d ok %d\n", nI + nP - 1, key ? 'I' : 'P', got, b.pos, L, b.err, ok);
            if (!ok && (key ? have_ref : 1)) {
                /* partial decode: keep MB rows safely before the failure, take the rest from the reference */
                int keep_rows = got / MBW - 1; if (keep_rows < 0) keep_rows = 0;
                memcpy(&cur.Y[keep_rows * 16][0], &ref.Y[keep_rows * 16][0], (size_t)(H - keep_rows * 16) * W);
                memcpy(&cur.U[keep_rows * 8][0], &ref.U[keep_rows * 8][0], (size_t)(H / 2 - keep_rows * 8) * (W / 2));
                memcpy(&cur.V[keep_rows * 8][0], &ref.V[keep_rows * 8][0], (size_t)(H / 2 - keep_rows * 8) * (W / 2));
            }
            if (ok || have_ref || got > NMB / 2) { tmp = cur; ref = tmp; have_ref = 1; }
            if (have_ref) nOut++;
            if (have_ref && !stats_only) {
                fputs("FRAME\n", stdout);
                fwrite(ref.Y, 1, sizeof ref.Y, stdout); fwrite(ref.U, 1, sizeof ref.U, stdout); fwrite(ref.V, 1, sizeof ref.V, stdout);
            }
            p += 16 + ln;
        } else {
            uint32_t ln = rd32(d + p + 4);
            if (!memcmp(d + p, "00db", 4)) { nA++; if (af) fwrite(d + p + 8, 1, ln, af); }
            if (ln > (uint32_t)n) break;
            p += 8 + ln;
        }
    }
    if (af) fclose(af);
    fprintf(stderr, "%s: I %ld (bad %ld)  P %ld (bad %ld, %.1f%%)  audio chunks %ld  frames out %ld\n",
            in, nI, badI, nP, badP, nP ? 100.0 * badP / nP : 0.0, nA, nOut);
    return 0;
}
