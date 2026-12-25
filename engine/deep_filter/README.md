# DeepFilterNet, as used by YetiNoise

`src/lib.rs` and `src/tract.rs` come from `libDF` in https://github.com/Rikorose/DeepFilterNet (main branch, 0.5.7-pre), by
Hendrik Schröter, licensed MIT or Apache-2.0 (`LICENSE-MIT`, `LICENSE-APACHE`). The model, `../models/DeepFilterNet3_onnx.tar.gz`,
is the unchanged DeepFilterNet3 file from the same place.

Changed here: `DfTract::fresh` is added (a second model from the same prepared networks); the rest is removals. Left out are the training, dataset, WebAssembly and C parts, the built-in default models, the
timing log lines, the loaders that read a model from a path, and the test. The processing code is unchanged.
