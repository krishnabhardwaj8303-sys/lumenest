"""Build the release ZIP (clean tree: no caches, no generated data/config, no node_modules).
Usage: python scripts/make_release_zip.py <out.zip>"""
import os, sys, zipfile
here = os.path.dirname(os.path.dirname(os.path.abspath(__file__))); out = os.path.abspath(sys.argv[1])
SKIP_DIRS = {"__pycache__", ".pytest_cache", "node_modules", ".venv", ".git"}
SKIP_FILES = {"config/app_settings.json", "config/hardware.json", "data/simulated/sim_sessions_index.json", "data/real/real_sessions_index.json"}
n = 0
with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
    for r, ds, fs in os.walk(here):
        ds[:] = sorted(d for d in ds if d not in SKIP_DIRS)
        rel_r = os.path.relpath(r, here).replace(os.sep, "/")
        for f in sorted(fs):
            rel = f if rel_r == "." else rel_r + "/" + f
            if f.endswith((".pyc", ".zip")) or rel in SKIP_FILES: continue
            if rel_r.startswith("data/") and not f in (".gitkeep", "README.md"): continue          # no generated data in the release
            z.write(os.path.join(r, f), "LUMENEST/" + rel); n += 1
print("wrote %s (%d files)" % (out, n))
