#!/usr/bin/env bash
# Injects one deliberate bug at a time into a COPY of the Phase-4 application code and checks that the
# tests/app suite notices (fail-fast). A "MISSED" line means a test gap.
set -u
HERE="$(cd "$(dirname "$0")/.." && pwd)"
detected=0; missed=0
mut() {   # name file python-replace-old python-replace-new
  local name="$1" file="$2" old="$3" new="$4" d; d=$(mktemp -d)
  rsync -a --exclude node_modules --exclude __pycache__ --exclude .pytest_cache "$HERE/" "$d/p/" 2>/dev/null || cp -r "$HERE" "$d/p"
  MUT_FILE="$d/p/$file" MUT_OLD="$old" MUT_NEW="$new" python3 - <<'PY' || { echo "  [INVALID MUTATION] $name"; missed=$((missed+1)); return; }
import os,sys
p=os.environ["MUT_FILE"]; s=open(p).read(); o=os.environ["MUT_OLD"]
if o not in s: sys.exit(1)
open(p,"w").write(s.replace(o,os.environ["MUT_NEW"],1))
PY
  if (cd "$d/p" && python3 -m pytest tests/app -x -q >/dev/null 2>&1); then echo "  MISSED   : $name"; missed=$((missed+1)); else echo "  detected : $name"; detected=$((detected+1)); fi
  rm -rf "$d"
}
S=core_python/lumenest_app/service.py; V=core_python/lumenest_app/server.py; T=core_python/lumenest_app/settings.py; R=core_python/lumenest_app/simulator.py; N=core_python/lumenest_app/session.py
mut "ingest: accept any source"            $S 'if src != self.source.name:' 'if False:'
mut "REAL allowed with internal simulator" $S 'if sensors == "internal" and source != DataSource.SIMULATED:' 'if False:'
mut "duration counts while stopped"        $S 'if self.engine.dose.state == SessionState.RUNNING:
                self.session_run_s' 'if True:
                self.session_run_s'
mut "ack never returns 409"                $S 'if not ok:
                raise ServiceError("nothing_to_ack"' 'if False:
                raise ServiceError("nothing_to_ack"'
mut "history since uses >="                $S 'if p["seq"] > since' 'if p["seq"] >= since'
mut "tilt limit setting not applied"       $S 'c.tilt.max_tilt_deg, c.tilt.hysteresis_deg = new.tilt_limit_deg, new.tilt_hysteresis_deg' 'pass'
mut "low duration setting not applied"     $S 'c.alert.low_threshold, c.alert.low_duration_ms = new.low_threshold, new.low_duration_s * 1000' 'c.alert.low_threshold = new.low_threshold'
mut "comp switches not applied"            $S 'self.engine.switches.tilt_enabled, self.engine.switches.temp_enabled = new.tilt_comp, new.temp_comp' 'pass'
mut "settings never persisted"             $S 'self.settings_store.save(self.settings, sim)' 'pass'
mut "disconnect flags persisted"           $S 'PERSISTED_SIM_KEYS = ("time_scale", "noise_pct", "room_temp_c", "report_ambient", "warmup_enabled")' 'PERSISTED_SIM_KEYS = ("time_scale", "noise_pct", "room_temp_c", "report_ambient", "warmup_enabled", "disconnect_light")'
mut "invalid sample still logged with value" $S '"value": _num(o.value) if o.value_valid else "", "unit"' '"value": _num(o.value), "unit"'
mut "state reports wrong source"           $S '"app_version": APP_VERSION, "source": self.source.name,' '"app_version": APP_VERSION, "source": "SIMULATED",'
mut "alert log mislabels acknowledgements" $S '"kind": "ack" if e.kind == EVENT_ACK else "state"' '"kind": "state"'
mut "stale index records of other source"  $N 'return [r for r in data if r.get("source") == self._src_name()]' 'return data'
mut "interrupted sessions reported completed" $N 'r["status"] = "interrupted"' 'r["status"] = "completed"'
mut "hysteresis rule dropped"              $T 'if "tilt_limit_deg" in cur and cur["tilt_hysteresis_deg"] >= cur["tilt_limit_deg"]:' 'if False:'
mut "settings range check dropped"         $T 'elif not (lo <= v <= hi):' 'elif False:'
mut "path traversal check dropped"         $V 'if not (full == root or full.startswith(root + os.sep)) or not os.path.isfile(full):' 'if not os.path.isfile(full):'
mut "body size limit dropped"              $V 'if n > MAX_BODY:' 'if False:'
mut "simulator: distance law wrong"        $R '(REF_DISTANCE_CM / c.distance_cm) ** 2' '(REF_DISTANCE_CM / c.distance_cm)'
mut "simulator: disconnect ignored"        $R 'if c.disconnect_light:' 'if False:'
mut "simulator: ND window ignored"         $R 's *= 1.0 if c.nd_window else 4.0' 'pass'
mut "simulator: warm-up never heats"       $R 'target = 1.0 if (self.c.led_percent > 0 and self.c.warmup_enabled) else 0.0' 'target = 0.0'
echo "detected=$detected missed=$missed"; [ "$missed" -eq 0 ]
