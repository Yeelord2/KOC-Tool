/* Accelerated equivalents of LZSS.py, adx.py and psx_adpcm.py.
 * No file IO, global state, format changes or runtime compilation.
 * Build from an x64 MSVC developer prompt:
 * cl /nologo /O2 /MT /LD /W4 native_codec.c /link /OUT:_native_codec.dll
 * Python retains the reference implementations and validates output as before.
 */
#include <stdint.h>
#include <stddef.h>
#include <stdlib.h>
#include <string.h>

#define API __declspec(dllexport)
#define RING 4096
#define MASK 4095
#define MATCH 17
#define NIL (-1)

API int koc_codec_version(void) { return 1; }

typedef struct {
    const uint8_t *data;
    size_t size;
    uint8_t ring[RING];
    int left[RING+1], right[RING+1], parent[RING+1];
    int64_t position[RING];
} Finder;

static int ring_pos(int64_t pos) { return (int)((pos+1)&MASK); }
static int byte_at(const Finder *f, int64_t pos) {
    return pos>=0 && (uint64_t)pos<f->size ? f->data[pos] : f->ring[ring_pos(pos)];
}
static void delete_node(Finder *f, int pos) {
    int replacement, old_parent;
    if (f->parent[pos]==NIL) { f->position[pos]=NIL; return; }
    if (f->right[pos]==NIL) replacement=f->left[pos];
    else if (f->left[pos]==NIL) replacement=f->right[pos];
    else {
        replacement=f->left[pos];
        if (f->right[replacement]!=NIL) {
            while (f->right[replacement]!=NIL) replacement=f->right[replacement];
            f->right[f->parent[replacement]]=f->left[replacement];
            if (f->left[replacement]!=NIL) f->parent[f->left[replacement]]=f->parent[replacement];
            f->left[replacement]=f->left[pos];
            f->parent[f->left[pos]]=replacement;
        }
        f->right[replacement]=f->right[pos];
        f->parent[f->right[pos]]=replacement;
    }
    old_parent=f->parent[pos];
    if (replacement!=NIL) f->parent[replacement]=old_parent;
    if (f->right[old_parent]==pos) f->right[old_parent]=replacement;
    else f->left[old_parent]=replacement;
    f->parent[pos]=f->left[pos]=f->right[pos]=NIL;
    f->position[pos]=NIL;
}
static void insert(Finder *f, int64_t data_pos, int *best, int *length) {
    int64_t stale=data_pos-(RING-MATCH+1), source;
    int pos, node=RING, cmp=1, n, old_parent;
    if (stale>=0 && f->position[ring_pos(stale)]==stale) delete_node(f,ring_pos(stale));
    pos=ring_pos(data_pos);
    f->ring[pos]=f->data[data_pos];
    *best=NIL; *length=0;
    if (!pos) { f->position[pos]=NIL; return; }
    if (f->parent[pos]!=NIL) delete_node(f,pos);
    f->position[pos]=data_pos;
    f->left[pos]=f->right[pos]=NIL;
    for (;;) {
        if (cmp>=0) {
            if (f->right[node]!=NIL) node=f->right[node];
            else { f->right[node]=pos; f->parent[pos]=node; return; }
        } else {
            if (f->left[node]!=NIL) node=f->left[node];
            else { f->left[node]=pos; f->parent[pos]=node; return; }
        }
        source=f->position[node];
        for (n=0;n<MATCH;n++) if (byte_at(f,source+n)!=byte_at(f,data_pos+n)) break;
        cmp=n==MATCH ? 0 : byte_at(f,data_pos+n)-byte_at(f,source+n);
        if (n>=*length) {
            *length=n; *best=node;
            if (n==MATCH) break;
        }
    }
    f->parent[pos]=f->parent[node]; f->left[pos]=f->left[node]; f->right[pos]=f->right[node];
    if (f->left[pos]!=NIL) f->parent[f->left[pos]]=pos;
    if (f->right[pos]!=NIL) f->parent[f->right[pos]]=pos;
    old_parent=f->parent[node];
    if (f->right[old_parent]==node) f->right[old_parent]=pos;
    else f->left[old_parent]=pos;
    f->parent[node]=f->left[node]=f->right[node]=NIL; f->position[node]=NIL;
}

API int koc_lzss_encode(const uint8_t *data, size_t size, uint8_t *out, size_t capacity, size_t *written) {
    Finder *f;
    size_t pos=0, end=0, flag_pos;
    int best, length, ignored, ignored_len, bit, j;
    /* Literal-only output plus a fresh flag and two-byte terminator bounds all streams. */
    if (size>INT64_MAX-MATCH || capacity<size || capacity-size<size/8+4) return 1;
    f=(Finder*)malloc(sizeof(Finder));
    if (!f) return 2;
    f->data=data; f->size=size;
    memset(f->ring,0,sizeof(f->ring));
    for (j=0;j<=RING;j++) f->left[j]=f->right[j]=f->parent[j]=NIL;
    for (j=0;j<RING;j++) f->position[j]=NIL;
    for (;;) {
        flag_pos=end++; out[flag_pos]=0;
        for (bit=0;bit<8;bit++) {
            if (pos==size) {
                out[end++]=0; out[end++]=0;
                free(f); *written=end; return 0;
            }
            insert(f,(int64_t)pos,&best,&length);
            if ((size_t)length>size-pos) length=(int)(size-pos);
            if (!ring_pos((int64_t)pos) || best==NIL || length<2) {
                length=1; out[flag_pos]|=(uint8_t)(1<<bit); out[end++]=data[pos];
            } else {
                out[end++]=(uint8_t)best; out[end++]=(uint8_t)(((length-2)<<4)|((best>>8)&15));
            }
            for (j=1;j<length;j++) insert(f,(int64_t)pos+j,&ignored,&ignored_len);
            pos+=(size_t)length;
        }
    }
}

/* prefix=SIZE_MAX requires an end marker; otherwise a prefix may end mid-token.
 * Both inspection and decoding enforce capacity and return the exact consumed length.
 */
API int koc_lzss_decode(const uint8_t *data, size_t size, uint8_t *out, size_t capacity,
                       size_t prefix, size_t *written, size_t *consumed) {
    uint8_t ring[RING]={0};
    size_t pos=0, end=0, count;
    int flags, bit, lo, hi, source, write_pos=1;
    while (end<prefix) {
        if (pos>=size) return 3;
        flags=data[pos++];
        for (bit=0;bit<8 && end<prefix;bit++) {
            if (flags&(1<<bit)) {
                if (pos>=size) return 4;
                if (end>=capacity) return 6;
                if (out) { out[end]=data[pos]; ring[write_pos]=data[pos]; write_pos=(write_pos+1)&MASK; }
                pos++; end++;
            } else {
                if (size-pos<2) return 5;
                lo=data[pos++]; hi=data[pos++]; source=lo|((hi&15)<<8);
                if (!source) { *written=end; *consumed=pos; return 0; }
                count=(size_t)((hi>>4)+2);
                if (count>prefix-end) count=prefix-end;
                if (count>capacity-end) return 6;
                if (out) {
                    size_t i;
                    for (i=0;i<count;i++) {
                        uint8_t value=ring[source]; source=(source+1)&MASK;
                        out[end+i]=value; ring[write_pos]=value; write_pos=(write_pos+1)&MASK;
                    }
                }
                end+=count;
            }
        }
    }
    *written=end; *consumed=pos; return 0;
}

static int clip16(int value) { return value>32767 ? 32767 : value< -32768 ? -32768 : value; }
static int floor_div(int value, int denominator) {
    /* Match Python //, including exact negative multiples. */
    return value<0 ? -1-((-1-value)/denominator) : value/denominator;
}

API int koc_adx_encode(const int16_t *pcm, size_t samples, int channels, int c0, int c1,
                      uint8_t *out, size_t capacity) {
    size_t blocks=samples/32+(samples%32!=0), b, out_pos=0;
    int hist1[2]={0}, hist2[2]={0}, ch, j, s0, s1, s2, d, min_d, max_d, scale, q;
    if ((channels!=1 && channels!=2) || blocks>SIZE_MAX/(18*(size_t)channels)
        || capacity<blocks*18*(size_t)channels) return 1;
    for (b=0;b<blocks;b++) for (ch=0;ch<channels;ch++) {
        uint8_t *frame=out+out_pos;
        out_pos+=18; memset(frame,0,18);
        s1=hist1[ch]; s2=hist2[ch]; min_d=max_d=0;
        for (j=0;j<32;j++) {
            size_t index=b*32+(size_t)j;
            s0=index<samples ? pcm[index*(size_t)channels+ch] : 0;
            d=s0+floor_div(-c0*s1-c1*s2,4096);
            if (d>max_d) max_d=d;
            if (d<min_d) min_d=d;
            s2=s1; s1=s0;
        }
        if (!max_d && !min_d) { hist1[ch]=s1; hist2[ch]=s2; continue; }
        scale=max_d/7> -min_d/8 ? max_d/7 : -min_d/8;
        if (!scale) scale=1;
        frame[0]=(uint8_t)(scale>>8); frame[1]=(uint8_t)scale;
        s1=hist1[ch]; s2=hist2[ch];
        for (j=0;j<32;j++) {
            size_t index=b*32+(size_t)j;
            s0=index<samples ? pcm[index*(size_t)channels+ch] : 0;
            d=s0+floor_div(-c0*s1-c1*s2,4096);
            q=floor_div(d+scale/2,scale);
            if (q>7) q=7; else if (q< -8) q=-8;
            if (!(j&1)) frame[2+j/2]=(uint8_t)((q&15)<<4);
            else frame[2+j/2]|=(uint8_t)(q&15);
            s0=clip16(q*scale+floor_div(c0*s1+c1*s2,4096));
            s2=s1; s1=s0;
        }
        hist1[ch]=s1; hist2[ch]=s2;
    }
    return 0;
}

static const int psx_coeff[5][2]={{0,0},{60,0},{115,-52},{98,-55},{122,-60}};
static int prediction(int filter, int s1, int s2) {
    return filter ? floor_div(psx_coeff[filter][0]*s1+psx_coeff[filter][1]*s2+32,64) : 0;
}

API int koc_psx_encode(const int16_t *pcm, size_t samples, uint8_t *out, size_t capacity) {
    size_t blocks=samples/28+(samples%28!=0), b;
    int old=0, older=0, block[28], nibs[28], best_nibs[28];
    int i,f,shift,s1,s2,pred,raw,decoded,error,clipped,best_filter,best_shift;
    int64_t error_sum,best_error;
    if (blocks>SIZE_MAX/16 || capacity<blocks*16) return 1;
    for (b=0;b<blocks;b++) {
        uint8_t *frame=out+b*16;
        for (i=0;i<28;i++) block[i]=b*28+(size_t)i<samples ? pcm[b*28+i] : 0;
        best_error=INT64_MAX; best_filter=best_shift=0;
        for (f=0;f<5;f++) for (shift=0;shift<=12;shift++) {
            s1=old; s2=older; error_sum=0; clipped=0;
            for (i=0;i<28;i++) {
                pred=prediction(f,s1,s2);
                raw=floor_div(block[i]-pred,1<<(12-shift));
                if (raw< -8) { raw=-8; clipped=1; }
                else if (raw>7) { raw=7; clipped=1; }
                decoded=clip16(raw*(1<<(12-shift))+pred);
                error=block[i]-decoded; error_sum+=(int64_t)error*error;
                nibs[i]=raw; s2=s1; s1=decoded;
            }
            if (clipped) error_sum*=2;
            if (error_sum<best_error) {
                best_error=error_sum; best_filter=f; best_shift=shift;
                memcpy(best_nibs,nibs,sizeof(nibs));
            }
        }
        memset(frame,0,16); frame[0]=(uint8_t)((best_filter<<4)|best_shift);
        s1=old; s2=older;
        for (i=0;i<28;i++) {
            raw=best_nibs[i];
            frame[2+i/2]|=(uint8_t)((raw&15)<<((i&1)*4));
            decoded=clip16(raw*(1<<(12-best_shift))+prediction(best_filter,s1,s2));
            s2=s1; s1=decoded;
        }
        old=s1; older=s2;
    }
    if (blocks) out[(blocks-1)*16+1]=3;
    return 0;
}

API int koc_psx_decode(const uint8_t *data, size_t size, int16_t *out, size_t capacity) {
    size_t blocks=size/16,b,pos=0;
    int s1=0,s2=0,i,filter,shift,nib,sample;
    if (blocks>SIZE_MAX/28 || capacity<blocks*28) return 1;
    for (b=0;b<blocks;b++) {
        const uint8_t *frame=data+b*16;
        filter=frame[0]>>4; if (filter>4) filter=4;
        shift=12-(frame[0]&15); if (shift<0) shift=0;
        for (i=0;i<28;i++) {
            nib=(frame[2+i/2]>>((i&1)*4))&15; if (nib>=8) nib-=16;
            sample=clip16(nib*(1<<shift)+prediction(filter,s1,s2));
            out[pos++]=(int16_t)sample; s2=s1; s1=sample;
        }
    }
    return 0;
}
