"""Writes third_party/licenses/DeepFilterNet-and-Rust-crates-NOTICE.txt: the licences of everything built into the engine dll.
Run after changing the engine's libraries:  python engine/licenses.py"""
import json
import os
import re
import subprocess

HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(HERE, "..", "third_party", "licenses", "DeepFilterNet-and-Rust-crates-NOTICE.txt")
LINE = "=" * 78


def built_in():
    """The packages that end up in the dll (not the ones used only while building)."""
    meta = json.loads(subprocess.run(["cargo", "metadata", "--format-version", "1", "--locked", "--filter-platform",
                                      "x86_64-pc-windows-msvc"], cwd=HERE, check=True, capture_output=True).stdout)
    packages = {p["id"]: p for p in meta["packages"]}
    nodes = {n["id"]: n for n in meta["resolve"]["nodes"]}

    def proc_macro(i):
        return any("proc-macro" in t["kind"] for t in packages[i]["targets"])
    seen, todo = set(), [meta["resolve"]["root"]]
    while todo:
        i = todo.pop()
        if i in seen or proc_macro(i):
            continue
        seen.add(i)
        todo += [d["pkg"] for d in nodes[i]["deps"] if any(k["kind"] is None for k in d["dep_kinds"])]
    seen.discard(meta["resolve"]["root"])
    return sorted((packages[i] for i in seen), key=lambda p: (p["name"] != "deep_filter", p["name"], p["version"]))


def main():
    out = ["YetiNoise engine: licenses of the software built into yetinoise_engine.dll",
           "DeepFilterNet (the DeepFilterNet3 model and the code that runs it) by Hendrik Schroeter, MIT or Apache-2.0:",
           "https://github.com/Rikorose/DeepFilterNet", ""]
    first, missing = {}, []
    for p in built_in():
        folder = os.path.dirname(p["manifest_path"])
        out += [LINE, f"{p['name']} {p['version']}  [{p['license'] or 'see below'}]  {p['repository'] or ''}".rstrip()]
        files = [f for f in sorted(os.listdir(folder)) if re.match(r"(licen[sc]e|copying|copyright|notice|unlicense)", f, re.I)
                 and os.path.isfile(os.path.join(folder, f))]
        if not files:
            missing.append(p["name"])
            out.append("(the package carries no license file; the license named above applies)")
        for f in files:
            with open(os.path.join(folder, f), encoding="utf-8", errors="replace") as h:
                text = "\n".join(ln.rstrip() for ln in h.read().splitlines()).strip()
            key = re.sub(r"\s+", " ", text)
            if key in first:
                out.append(f"--- {f}: the same text as {first[key]}")
            else:
                first[key] = f"{p['name']} {p['version']}, {f}"
                out += [f"--- {f}", text]
    with open(OUT, "w", encoding="utf-8", newline="\n") as h:
        h.write("\n".join(out) + "\n")
    print(f"{os.path.basename(OUT)}: {len(built_in())} packages; without a license file: {', '.join(missing) or 'none'}")


if __name__ == "__main__":
    main()
