# Third-party components

HushMic is free software under the GNU GPL v3 (see `LICENSE`). It uses and ships these components:

| Component | What it does | License | Source |
|---|---|---|---|
| Equalizer APO 1.4.2 | Runs the filters on the microphone inside Windows | GPL-2.0-or-later | https://sourceforge.net/projects/equalizerapo/ |
| noise-suppression-for-voice 1.22 (RNNoise VST, `rnnoise_stereo.dll`) | AI noise suppression | GPL-3.0 | https://github.com/werman/noise-suppression-for-voice |
| RNNoise (inside the plugin above) | Noise suppression library | BSD-3-Clause | https://github.com/xiph/rnnoise |
| DeepFilterNet 0.5.6 (`deep_filter_ladspa.dll`, code, models and the Rust libraries built into it) | Second AI noise suppression engine (optional) | MIT OR Apache-2.0 | https://github.com/Rikorose/DeepFilterNet |
| HushMic DeepFilterNet wrapper (`hushmic_df.dll`) | Lets Equalizer APO run DeepFilterNet | GPL-3.0-or-later | `dsp/df_wrapper.c` in this repository |
| Python | Runtime | PSF License | https://python.org |
| Libraries built into Python (zlib, expat, libffi, libmpdec, bzip2, xz) | Used by the runtime | zlib / MIT / BSD (see `Python-third-party-notices.txt`) | https://python.org |
| Microsoft Visual C++ runtime | Used by the runtime | Microsoft redistributable license | https://learn.microsoft.com/cpp/windows/latest-supported-vc-redist |
| sounddevice + PortAudio | Recording test and level meter | MIT | https://github.com/spatialaudio/python-sounddevice |
| NumPy (with OpenBLAS) | Audio math | BSD-3-Clause (bundled parts: see `NumPy-LICENSE.txt`) | https://numpy.org |
| pystray | Icon next to the clock | LGPL-3.0 | https://github.com/moses-palmer/pystray |
| Pillow | Icon image | MIT-CMU (HPND) | https://python-pillow.org |
| Tcl/Tk | Window toolkit | Tcl/Tk license | https://www.tcl-lang.org |
| PortAudio (with ASIO support) | Audio input/output used by sounddevice | MIT (ASIO SDK: GPL-3.0) | http://www.portaudio.com |
| OpenSSL | Secure connection for update checks | Apache-2.0 | https://www.openssl.org |
| cffi, pycparser | Used by sounddevice | MIT / BSD-3-Clause | https://github.com/python-cffi/cffi |
| psutil, PyYAML | System information / bundled by the packager | BSD-3-Clause / MIT | https://github.com/giampaolo/psutil, https://pyyaml.org |

The full license texts are in `third_party/licenses/` and are installed with the app in its `licenses` folder.
