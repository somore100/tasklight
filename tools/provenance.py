#!/usr/bin/env python3
# TaskLight · tools/provenance.py
# Original work by somore100 · https://github.com/somore100/tasklight
# Copyright (c) 2026 somore100 · SPDX-License-Identifier: LicenseRef-TaskLight-1.0

"""
Keeps the ownership header at the top of every source file up to date.

    python3 tools/provenance.py            # show what would change (default)
    python3 tools/provenance.py --apply    # write the headers
    python3 tools/provenance.py --check    # exit 1 if any header is missing or stale

The header text comes from .provenance.toml (project, author, year, repo, and
license only if one was chosen). Rules:
  * a file that already carries someone else's copyright/SPDX notice is skipped
    and reported, never changed;
  * only our own header block is ever replaced (it is found by its marker line);
  * running it twice changes nothing.
"""
import argparse, fnmatch, os, re, sys
try:
    import tomllib
except ImportError:                      # Python < 3.11
    sys.exit("provenance.py needs Python 3.11+ (tomllib)")

MARKER = "Original work by"
HASH  = ("#",  {".py", ".spec", ".sh", ".gd", ".luc", ".rb"})
SLASH = ("//", {".js", ".ts", ".rs", ".cs", ".kt", ".kts", ".java", ".c", ".h"})
PREFIX = {ext: p for p, exts in (HASH, SLASH) for ext in exts}
FOREIGN = re.compile(r"copyright|spdx-license-identifier", re.I)


def load_config(root):
    with open(os.path.join(root, ".provenance.toml"), "rb") as f:
        cfg = tomllib.load(f)
    for key in ("project", "author", "year", "repo"):
        if not cfg.get(key):
            sys.exit(f".provenance.toml: '{key}' is required")
    return cfg


def header_lines(cfg, rel, prefix):
    third = f"Copyright (c) {cfg['year']} {cfg['author']}"
    if cfg.get("license"):               # only when a license was actually chosen
        third += f" · SPDX-License-Identifier: {cfg['license']}"
    return [f"{prefix} {cfg['project']} · {rel}",
            f"{prefix} {MARKER} {cfg['author']} · {cfg['repo']}",
            f"{prefix} {third}"]


def find_files(root, cfg):
    skip = cfg.get("exclude", [])
    for dirpath, dirs, files in os.walk(root):
        dirs[:] = sorted(d for d in dirs if not any(fnmatch.fnmatch(d, g) for g in skip))
        for name in sorted(files):
            if os.path.splitext(name)[1] in PREFIX and not any(fnmatch.fnmatch(name, g) for g in skip):
                yield os.path.join(dirpath, name)


def process(path, root, cfg):
    """Returns (status, new_bytes_or_None). status: ok | add | update | foreign | empty."""
    rel = os.path.relpath(path, root).replace(os.sep, "/")
    prefix = PREFIX[os.path.splitext(path)[1]]
    raw = open(path, "rb").read()
    if not raw.strip():
        return "empty", None
    nl = "\r\n" if b"\r\n" in raw else "\n"
    lines = raw.decode("utf-8").split(nl)
    want = header_lines(cfg, rel, prefix)

    # leading lines that must stay first: shebang, encoding cookie
    top = 0
    if lines[0].startswith("#!"): top = 1
    if prefix == "#" and top < len(lines) and re.match(r"#.*coding[:=]\s*[-\w.]+", lines[top]) and top < 2:
        top += 1

    # our existing block: consecutive comment lines around the marker
    mark = next((i for i in range(top, min(len(lines), top + 8)) if MARKER in lines[i]), None)
    if mark is not None:
        start = mark
        while start > top and lines[start - 1].startswith(prefix): start -= 1
        end = mark + 1
        while end < len(lines) and lines[end].startswith(prefix): end += 1
        if lines[start:end] == want:
            return "ok", None
        new = lines[:start] + want + lines[end:]
        return "update", nl.join(new).encode("utf-8")

    if any(FOREIGN.search(l) for l in lines[:40]):
        return "foreign", None
    gap = [""] if top < len(lines) and lines[top].strip() else []
    new = lines[:top] + want + gap + lines[top:]
    return "add", nl.join(new).encode("utf-8")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--apply", action="store_true", help="write the headers")
    ap.add_argument("--check", action="store_true", help="exit 1 if any header is missing or stale")
    ap.add_argument("--root", default=os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    args = ap.parse_args()
    root = os.path.abspath(args.root)
    cfg = load_config(root)

    counts, changed = {}, 0
    for path in find_files(root, cfg):
        status, new = process(path, root, cfg)
        counts[status] = counts.get(status, 0) + 1
        rel = os.path.relpath(path, root)
        if status in ("add", "update"):
            changed += 1
            if args.apply:
                with open(path, "wb") as f: f.write(new)
            print(f"{'wrote' if args.apply else 'would ' + status:<10} {rel}")
        elif status == "foreign":
            print(f"{'skipped':<10} {rel}  (already has a copyright/SPDX notice)")
    print("summary: " + ", ".join(f"{n} {s}" for s, n in sorted(counts.items())))
    if args.check and changed:
        print("provenance headers are missing or stale: run  python3 tools/provenance.py --apply")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
