/* Minimal VST2 plugin interface (written from scratch, no Steinberg SDK), shared by HushMic's own plugins.
 * License: GPL-3.0-or-later. */
#ifndef HUSHMIC_VST2_H
#define HUSHMIC_VST2_H
#include <stdint.h>
#include <string.h>

typedef struct AEffect AEffect;
typedef intptr_t (*HostCb)(AEffect *, int32_t, int32_t, intptr_t, void *, float);
typedef intptr_t (*DispatchFn)(AEffect *, int32_t, int32_t, intptr_t, void *, float);
typedef void (*ProcessFn)(AEffect *, float **, float **, int32_t);
typedef void (*ProcessDblFn)(AEffect *, double **, double **, int32_t);
typedef void (*SetParamFn)(AEffect *, int32_t, float);
typedef float (*GetParamFn)(AEffect *, int32_t);

struct AEffect {
    int32_t magic;
    DispatchFn dispatcher;
    ProcessFn process;
    SetParamFn setParameter;
    GetParamFn getParameter;
    int32_t numPrograms, numParams, numInputs, numOutputs;
    int32_t flags;
    intptr_t resvd1, resvd2;
    int32_t initialDelay, realQualities, offQualities;
    float ioRatio;
    void *object, *user;
    int32_t uniqueID, version;
    ProcessFn processReplacing;
    ProcessDblFn processDoubleReplacing;
    char future[56];
};

static void vst_copystr(void *dst, const char *s, size_t max) {
    strncpy((char *)dst, s, max - 1);
    ((char *)dst)[max - 1] = 0;
}
#endif
