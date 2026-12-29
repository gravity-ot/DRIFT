/* DRIFT 3.1. Four pixels at a time using baseline x64 SSE2.
   One network inference per low-resolution pixel, shared across colour channels. */
#include <emmintrin.h>
#include <string.h>
#ifdef _WIN32
#define API __declspec(dllexport)
#else
#define API
#endif
typedef unsigned char byte;
typedef __m128 F;
#define splat(x) _mm_set1_ps(x)
static inline F read4(const byte* p) {
    int a; memcpy(&a,p,4);
    __m128i z=_mm_setzero_si128();
    return _mm_cvtepi32_ps(_mm_unpacklo_epi16(_mm_unpacklo_epi8(_mm_cvtsi32_si128(a),z),z));
}
static inline F limit(F v,float cap){return _mm_max_ps(splat(-cap),_mm_min_ps(splat(cap),v));}
static inline void add8(byte* row,__m128i biases) {
    /* Three interleaved BGR channels. Widen 24 bytes into three groups of 8. */
    const __m128i z=_mm_setzero_si128();
    __m128i a=_mm_shufflelo_epi16(biases,_MM_SHUFFLE(1,0,0,0));
    a=_mm_unpacklo_epi64(a,_mm_shufflelo_epi16(biases,_MM_SHUFFLE(2,2,1,1)));
    __m128i hi=_mm_srli_si128(biases,8);
    __m128i b=_mm_shufflelo_epi16(biases,_MM_SHUFFLE(3,3,3,2));
    b=_mm_unpacklo_epi64(b,_mm_shufflelo_epi16(hi,_MM_SHUFFLE(1,0,0,0)));
    __m128i c=_mm_shufflelo_epi16(hi,_MM_SHUFFLE(2,2,1,1));
    c=_mm_unpacklo_epi64(c,_mm_shufflelo_epi16(hi,_MM_SHUFFLE(3,3,3,2)));
    __m128i first=_mm_loadu_si128((const __m128i*)row);
    __m128i last=_mm_loadl_epi64((const __m128i*)(row+16));
    a=_mm_add_epi16(a,_mm_unpacklo_epi8(first,z));
    b=_mm_add_epi16(b,_mm_unpackhi_epi8(first,z));
    c=_mm_add_epi16(c,_mm_unpacklo_epi8(last,z));
    _mm_storeu_si128((__m128i*)row,_mm_packus_epi16(a,b));
    _mm_storel_epi64((__m128i*)(row+16),_mm_packus_epi16(c,z));
}
API void enhance31(const byte *restrict src, byte *restrict dst, int w,int h,int y0,int y1,
 const float *restrict ker,const float *restrict b,const float *restrict output,float amount) {
 if(w<6 || h<3 || y0<1 || y1>=h)return;
 for(int y=y0;y<y1;y++)for(int x=1;x<w-1;x+=4){
    /* At the right border, overlap the previous group for inference only. */
    int left=x<=w-5?x:w-5;
    F u[9],f[6],v[4];
    for(int k=0;k<9;k++)u[k]=read4(src+(y-1+k/3)*w+left-1+k%3);
    for(int j=0;j<6;j++){
        F a=splat(b[j]);
        for(int k=0;k<9;k++)a=_mm_add_ps(a,_mm_mul_ps(splat(ker[j*9+k]),u[k]));
        f[j]=_mm_max_ps(_mm_setzero_ps(),a);
    }
    F neighbours=_mm_add_ps(_mm_add_ps(u[1],u[7]),_mm_add_ps(u[3],u[5]));
    F edge=limit(_mm_mul_ps(_mm_sub_ps(u[4],_mm_mul_ps(neighbours,splat(.25f))),splat(amount)),13.f);
    for(int p=0;p<4;p++){
        F a=splat(output[p*7+6]);
        for(int j=0;j<6;j++)a=_mm_add_ps(a,_mm_mul_ps(f[j],splat(output[p*7+j])));
        v[p]=limit(_mm_add_ps(a,edge),26.f);
    }
    for(int j=0;j<2;j++){
        byte* q=dst+3*((2*y+j)*2*w+left*2);
        __m128i r0=_mm_cvtps_epi32(_mm_unpacklo_ps(v[j*2],v[j*2+1]));
        __m128i r1=_mm_cvtps_epi32(_mm_unpackhi_ps(v[j*2],v[j*2+1]));
        __m128i adj=_mm_packs_epi32(r0,r1);
        if(left==x)add8(q,adj);
        else{
            short ds[8];_mm_storeu_si128((__m128i*)ds,adj);
            for(int k=(x-left)*6;k<24;k++){
                int val=q[k]+ds[k/3];q[k]=(byte)(val<0?0:val>255?255:val);
            }
        }
    }
 }
}
/* Full-resolution residual model for softened or compressed frames.
   The network receives mean-centred samples and uses paired ReLU gates. */
API void restore31(const byte* restrict src, byte* restrict dst,int w,int h,int y0,int y1,
 const float* restrict ker,const float* restrict b,const float* restrict weights,float amount) {
 if(w<10 || h<3 || y0<1 || y1>=h)return;
 for(int y=y0;y<y1;y++)for(int x=1;x<w-1;x+=8) {
    int left=x<=w-9?x:w-9;
    __m128i residual[2];
    for(int group=0;group<2;group++){
      F u[9],sum=_mm_setzero_ps();
      for(int k=0;k<9;k++)u[k]=read4(src+(y-1+k/3)*w+left-1+k%3+group*4);
      for(int j=0;j<8;j++){
        F v=_mm_setzero_ps();
        for(int k=0;k<9;k++)v=_mm_add_ps(v,_mm_mul_ps(u[k],splat(ker[j*9+k])));
        F pos=_mm_max_ps(_mm_setzero_ps(),_mm_add_ps(v,splat(b[j])));
        F neg=_mm_max_ps(_mm_setzero_ps(),_mm_sub_ps(splat(b[j]),v));
        sum=_mm_add_ps(sum,_mm_mul_ps(_mm_sub_ps(pos,neg),splat(weights[j])));
      }
      residual[group]=_mm_cvtps_epi32(limit(_mm_mul_ps(sum,splat(amount)),22.f));
    }
    __m128i delta=_mm_packs_epi32(residual[0],residual[1]);
    byte *q=dst+3*(y*w+left);
    if(x==left)add8(q,delta);
    else {
      short ds[8];_mm_storeu_si128((__m128i*)ds,delta);
      for(int k=(x-left)*3;k<24;k++){int v=q[k]+ds[k/3];q[k]=(byte)(v<0?0:v>255?255:v);}
    }
 }
}
