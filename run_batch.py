"""
run_batch.py
============

Loops a cohort of seeds through `randomize_ghalab.py`, spawning a fresh
Blender process per variant so rigid-body state and Python globals stay
clean between runs.

Usage
-----
    python3 run_batch.py --count 20
    python3 run_batch.py --count 20 --output-dir ./variants
    python3 run_batch.py --seeds 1 2 7 42 --blender /Applications/Blender.app/Contents/MacOS/Blender

Arguments
---------
    --count N          : run seeds 0..N-1 (default 10)
    --seeds S [S ...]  : explicit list of seeds, overrides --count
    --blend PATH       : source .blend file (default: ghalab.blend next to this script)
    --output-dir PATH  : where variants land (default: ./variants)
    --blender PATH     : blender executable (default: `blender` on PATH)
    --jobs N           : run N Blender processes in parallel (default 1)
    --keep-cache       : preserve the point-cache bake inside each saved .blend

Notes
-----
    * Each variant is baked for physics inside Blender to validate the ball
      visibility constraint. Baking is serial inside one Blender, but
      `--jobs > 1` runs independent Blender processes concurrently.
    * A `batch_manifest.json` summarizing the run is written into
      --output-dir once everything finishes.
"""

from __future__ import annotations

import argparse
import concurrent.futures as cf
import json
import os
import shlex
import subprocess
import sys
import time
from pathlib import Path


HERE = Path(__file__).resolve().parent
DEFAULT_BLEND = HERE / "ghalab.blend"
DEFAULT_SCRIPT = HERE / "randomize_ghalab.py"


def run_one(seed: int, blender_exe: str, blend_path: Path, script_path: Path,
            out_dir: Path, keep_cache: bool) -> dict:
    """Spawn a Blender subprocess to produce one variant."""
    extra = ["--seed", str(seed), "--output-dir", str(out_dir)]
    if keep_cache:
        extra.append("--keep-cache")
    cmd = [
        blender_exe,
        "--background",
        str(blend_path),
        "--python", str(script_path),
        "--",
        *extra,
    ]
    started = time.time()
    result = subprocess.run(cmd, capture_output=True, text=True)
    elapsed = time.time() - started

    record = {
        "seed": seed,
        "returncode": result.returncode,
        "elapsed_sec": round(elapsed, 2),
        "stdout_tail": "\n".join(result.stdout.splitlines()[-20:]),
        "stderr_tail": "\n".join(result.stderr.splitlines()[-20:]),
        "cmd": " ".join(shlex.quote(c) for c in cmd),
    }
    sidecar = out_dir / f"ghalab_rand_{seed:04d}.json"
    if sidecar.exists():
        try:
            record["params"] = json.loads(sidecar.read_text())
        except Exception:
            pass
    return record


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--count", type=int, default=10)
    ap.add_argument("--seeds", type=int, nargs="+")
    ap.add_argument("--blend", type=Path, default=DEFAULT_BLEND)
    ap.add_argument("--script", type=Path, default=DEFAULT_SCRIPT)
    ap.add_argument("--output-dir", type=Path, default=HERE / "variants")
    ap.add_argument("--blender", default=os.environ.get("BLENDER", "blender"))
    ap.add_argument("--jobs", type=int, default=1)
    ap.add_argument("--keep-cache", action="store_true")
    args = ap.parse_args()

    seeds = args.seeds if args.seeds else list(range(args.count))
    args.output_dir.mkdir(parents=True, exist_ok=True)

    if not args.blend.exists():
        sys.exit(f"source .blend not found: {args.blend}")
    if not args.script.exists():
        sys.exit(f"randomizer script not found: {args.script}")

    print(f"Running {len(seeds)} variants with jobs={args.jobs}")
    print(f"  blender : {args.blender}")
    print(f"  blend   : {args.blend}")
    print(f"  output  : {args.output_dir}")

    records = []
    if args.jobs <= 1:
        for seed in seeds:
            rec = run_one(seed, args.blender, args.blend, args.script,
                          args.output_dir, args.keep_cache)
            status = "OK" if rec["returncode"] == 0 else f"FAIL({rec['returncode']})"
            print(f"  seed {seed:4d}  {status}  {rec['elapsed_sec']:.1f}s")
            if rec["returncode"] != 0:
                print("    stderr tail:")
                for line in rec["stderr_tail"].splitlines():
                    print(f"      {line}")
            records.append(rec)
    else:
        with cf.ThreadPoolExecutor(max_workers=args.jobs) as pool:
            futures = {
                pool.submit(run_one, s, args.blender, args.blend, args.script,
                            args.output_dir, args.keep_cache): s
                for s in seeds
            }
            for fut in cf.as_completed(futures):
                rec = fut.result()
                status = "OK" if rec["returncode"] == 0 else f"FAIL({rec['returncode']})"
                print(f"  seed {rec['seed']:4d}  {status}  {rec['elapsed_sec']:.1f}s")
                records.append(rec)

    manifest = {
        "source_blend": str(args.blend),
        "output_dir": str(args.output_dir),
        "n_requested": len(seeds),
        "n_success": sum(1 for r in records if r["returncode"] == 0),
        "records": sorted(records, key=lambda r: r["seed"]),
    }
    (args.output_dir / "batch_manifest.json").write_text(json.dumps(manifest, indent=2))
    print(f"\nWrote manifest: {args.output_dir / 'batch_manifest.json'}")
    print(f"Success rate: {manifest['n_success']}/{manifest['n_requested']}")


if __name__ == "__main__":
    main()
