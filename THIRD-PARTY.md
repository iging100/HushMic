# Third-party components

YetiNoise is free software under the GNU GPL v3 (see `LICENSE`). It uses and ships these components:

| Component | What it does | License | Source |
|---|---|---|---|
| Equalizer APO 1.4.2 | Runs the filters on the microphone inside Windows | GPL-2.0-or-later | https://sourceforge.net/projects/equalizerapo/ |
| DeepFilterNet3 by Hendrik Schröter (model and code, built into `yetinoise_engine.dll`, source in `engine\`) | AI noise suppression, shown in the program as "Yeti Noise" | MIT or Apache-2.0 | https://github.com/Rikorose/DeepFilterNet |
| Rust crates linked into `yetinoise_engine.dll` (tract, realfft and others) | Libraries | MIT / Apache-2.0 and similar, listed with their texts in `licenses\DeepFilterNet-and-Rust-crates-NOTICE.txt` | crates.io |
| Python | Runtime | PSF License | https://python.org |
| Libraries built into Python (zlib, expat, libffi, libmpdec, bzip2, xz, Zstandard) | Used by the runtime | zlib / MIT / BSD (see `Python-third-party-notices.txt`) | https://python.org |
| Microsoft Visual C++ runtime | Used by the runtime | Microsoft redistributable license | https://learn.microsoft.com/cpp/windows/latest-supported-vc-redist |
| sounddevice + PortAudio | Recording test and the live sound picture | MIT | https://github.com/spatialaudio/python-sounddevice |
| NumPy (with OpenBLAS) | Audio math | BSD-3-Clause (bundled parts: see `NumPy-LICENSE.txt`) | https://numpy.org |
| pystray | Icon next to the clock | LGPL-3.0 | https://github.com/moses-palmer/pystray |
| six | Used by pystray | MIT | https://github.com/benjaminp/six |
| Pillow | Icon image | MIT-CMU (HPND) | https://python-pillow.org |
| pywebview | The program's window | BSD-3-Clause | https://github.com/r0x0r/pywebview |
| Microsoft WebView2 SDK files (`Microsoft.Web.WebView2.*.dll`, `WebView2Loader.dll`, shipped inside pywebview) | Connect the window to the WebView2 that is part of Windows | BSD-3-Clause | https://www.nuget.org/packages/Microsoft.Web.WebView2 |
| pythonnet, clr_loader | Used by pywebview | MIT | https://github.com/pythonnet/pythonnet |
| bottle | Used by pywebview | MIT | https://bottlepy.org |
| proxy_tools | Used by pywebview | BSD-2-Clause; its code comes from Werkzeug, BSD-3-Clause | https://github.com/jtushman/proxy_tools |
| typing_extensions | Used by pywebview | PSF-2.0 | https://github.com/python/typing_extensions |
| PortAudio (with ASIO support) | Audio input/output used by sounddevice | MIT (ASIO SDK: GPL-3.0) | http://www.portaudio.com |
| OpenSSL | Secure connection for update checks | Apache-2.0 | https://www.openssl.org |
| cffi, pycparser | Used by sounddevice | MIT / BSD-3-Clause | https://github.com/python-cffi/cffi |

The full license texts are in `third_party/licenses/` and are installed with the app in its `licenses` folder.
