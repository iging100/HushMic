/* HushMic DeepFilterNet wrapper: a VST2 plugin for Equalizer APO that runs the official DeepFilterNet LADSPA
 * plugin (deep_filter_ladspa.dll, MIT OR Apache-2.0, github.com/Rikorose/DeepFilterNet) placed in the same folder.
 * The two channels are mixed to one (a microphone is mono), cleaned once, and sent to both outputs: half the CPU.
 *
 * Parameters (0..1):  0 "Atten" -> attenuation limit 0..100 dB (1 = no limit; lower = gentler, keeps some noise)
 *                      1 "Gate"  -> processing threshold -15..+35 dB SNR (-15 = official default) (higher = frames that look like noise are
 *                                   silenced more eagerly, so pauses get quiet; too high starts to cut soft speech)
 * Needs 48 kHz; at any other rate the sound passes through unchanged.
 * License: GPL-3.0-or-later (this wrapper).
 * Build: zig cc -shared -O2 -target x86_64-windows-gnu df_wrapper.c -o hushmic_df.dll -lm -lwinmm
 */
#include <windows.h>
#include <mmsystem.h>
#include <stdlib.h>
#include <math.h>
#include "vst2.h"

typedef struct {
    unsigned long UniqueID; const char *Label; int Properties; const char *Name, *Maker, *Copyright;
    unsigned long PortCount; const int *PortDescriptors; const char *const *PortNames; const void *PortRangeHints;
    void *ImplementationData;
    void *(*instantiate)(const void *, unsigned long);
    void (*connect_port)(void *, unsigned long, float *);
    void (*activate)(void *);
    void (*run)(void *, unsigned long);
    void (*run_adding)(void *, unsigned long);
    void (*set_run_adding_gain)(void *, float);
    void (*deactivate)(void *);
    void (*cleanup)(void *);
} LadspaDesc;
typedef const LadspaDesc *(*LadspaFn)(unsigned long);

enum { BLK = 4096 };
typedef struct {
    AEffect fx;
    float p0, p1, sr;
    const LadspaDesc *d;
    void *h;
    float ctl[6];          /* atten, min thr, max erb, max df, min buffer, post filter beta */
    float in[BLK], out[BLK];
    int on, timer;
} Df;

static HMODULE g_dll;
static LadspaFn g_get;

static void load_ladspa(void) {
    if (g_get) return;
    char path[MAX_PATH];
    HMODULE self = 0;
    if (!GetModuleHandleExA(GET_MODULE_HANDLE_EX_FLAG_FROM_ADDRESS | GET_MODULE_HANDLE_EX_FLAG_UNCHANGED_REFCOUNT,
                            (LPCSTR)&load_ladspa, &self)) return;
    DWORD n = GetModuleFileNameA(self, path, MAX_PATH);
    if (!n) return;
    while (n && path[n - 1] != '\\') n--;
    path[n] = 0;
    strcat(path, "deep_filter_ladspa.dll");
    SetEnvironmentVariableA("RUST_LOG", "off");   /* no log output inside the audio service */
    g_dll = LoadLibraryExA(path, 0, LOAD_WITH_ALTERED_SEARCH_PATH);
    if (g_dll) g_get = (LadspaFn)GetProcAddress(g_dll, "ladspa_descriptor");
}

static void df_stop(Df *x) {
    if (x->timer) { timeEndPeriod(1); x->timer = 0; }
    if (x->h) {
        if (x->d->deactivate) x->d->deactivate(x->h);
        x->d->cleanup(x->h);
        x->h = 0;
    }
}

static void df_start(Df *x) {
    df_stop(x);
    if (!g_get || x->sr < 47990.f || x->sr > 48010.f) return;      /* only 48 kHz */
    x->d = g_get(0);                                              /* 0 = mono */
    if (!x->d) return;
    /* The plugin waits for its worker thread with sleep(2 ms). Windows' default timer tick is ~15 ms, which the
     * plugin reads as "too slow" and answers with more and more delay (and finally a crash). 1 ms ticks fix it. */
    timeBeginPeriod(1); x->timer = 1;
    x->h = x->d->instantiate(x->d, 48000);
    if (!x->h) return;
    x->ctl[0] = 100.f * x->p0;
    x->ctl[1] = -15.f + 50.f * x->p1;  /* min processing threshold: frames below this SNR are treated as pure noise */
    x->ctl[2] = 35.f; x->ctl[3] = 35.f; x->ctl[4] = 0.f; x->ctl[5] = 0.f;
    for (int i = 0; i < 6; i++) x->d->connect_port(x->h, 2 + i, &x->ctl[i]);
    if (x->d->activate) x->d->activate(x->h);
}

static void proc(AEffect *e, float **in, float **out, int32_t n) {
    Df *x = (Df *)e->object;
    if (!x->h || !x->on) {            /* passthrough */
        if (in[0] != out[0]) memcpy(out[0], in[0], n * sizeof(float));
        if (in[1] != out[1]) memcpy(out[1], in[1], n * sizeof(float));
        return;
    }
    x->ctl[0] = 100.f * x->p0;
    x->ctl[1] = -15.f + 50.f * x->p1;
    for (int off = 0; off < n; off += BLK) {
        int m = n - off < BLK ? n - off : BLK;
        for (int i = 0; i < m; i++) x->in[i] = 0.5f * (in[0][off + i] + in[1][off + i]);
        x->d->connect_port(x->h, 0, x->in);
        x->d->connect_port(x->h, 1, x->out);
        x->d->run(x->h, m);
        memcpy(out[0] + off, x->out, m * sizeof(float));
        memcpy(out[1] + off, x->out, m * sizeof(float));
    }
}

static void setp(AEffect *e, int32_t i, float v) {
    Df *x = (Df *)e->object;
    float c = v < 0 ? 0 : v > 1 ? 1 : v;
    if (i == 0) x->p0 = c;
    else if (i == 1) x->p1 = c;
}
static float getp(AEffect *e, int32_t i) { Df *x = (Df *)e->object; return i == 0 ? x->p0 : i == 1 ? x->p1 : 0.f; }

static intptr_t disp(AEffect *e, int32_t op, int32_t idx, intptr_t val, void *ptr, float opt) {
    Df *x = (Df *)e->object;
    switch (op) {
    case 1: df_stop(x); free(x); return 1;                              /* effClose */
    case 10: x->sr = opt > 0 ? opt : 48000.f; return 1;                 /* setSampleRate */
    case 12:                                                            /* mainsChanged */
        if (val) { df_start(x); x->on = 1; } else { x->on = 0; df_stop(x); }
        return 1;
    case 6: vst_copystr(ptr, "dB", 8); return 1;
    case 7: { char s[8]; int v = (int)(100.f * (idx == 1 ? x->p1 : x->p0) + 0.5f), k = 0; char t[4];
        do { t[k++] = '0' + v % 10; v /= 10; } while (v && k < 4);
        int j = 0; while (k) s[j++] = t[--k]; s[j] = 0; vst_copystr(ptr, s, 8); return 1; }
    case 8: vst_copystr(ptr, idx == 1 ? "Gate" : "Atten", 8); return 1;
    case 45: vst_copystr(ptr, "HushMic DeepFilterNet", 32); return 1;
    case 47: vst_copystr(ptr, "HushMic", 64); return 1;
    case 48: vst_copystr(ptr, "HushMic DeepFilterNet", 64); return 1;
    case 49: return 1000;
    case 58: return 2400;
    case 35: return 1;
    default: return 0;
    }
}

__declspec(dllexport) AEffect *VSTPluginMain(HostCb host) {
    (void)host;
    Df *x = (Df *)calloc(1, sizeof(Df));
    if (!x) return 0;
    load_ladspa();
    AEffect *e = &x->fx;
    e->magic = ('V' << 24) | ('s' << 16) | ('t' << 8) | 'P';
    e->dispatcher = disp; e->setParameter = setp; e->getParameter = getp;
    e->numParams = 2; e->numInputs = 2; e->numOutputs = 2;
    e->flags = 1 << 4;
    e->ioRatio = 1.f; e->object = x;
    e->uniqueID = ('H' << 24) | ('M' << 16) | ('D' << 8) | 'F';
    e->version = 1000;
    e->processReplacing = proc; e->process = proc;
    e->initialDelay = 960;
    x->p0 = 1.f; x->p1 = 0.f; x->sr = 48000.f;
    return e;
}
__declspec(dllexport) AEffect *main_plugin(HostCb host) { return VSTPluginMain(host); }
