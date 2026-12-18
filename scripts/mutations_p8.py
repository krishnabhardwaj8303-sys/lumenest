TESTS = ["tests/system", "tests/docs", "-k", "not shell_launcher"]
SY = "core_python/lumenest_app/system_api.py"
MUTATIONS = [
 ("selfcheck: isolation self-test always passes", SY, "refused and accepted, \"a SIMULATED", "True, \"a SIMULATED"),
 ("selfcheck: frozen-core hash not compared", SY, "or hashlib.sha256(open(fp, \"rb\").read()).hexdigest() != digest:", "or False:"),
 ("selfcheck: missing frozen file not detected", SY, "if not os.path.isfile(fp) or", "if False or"),
 ("selfcheck: status aggregation ignores FAIL", SY, "status = \"FAIL\" if any(c[\"status\"] == \"FAIL\" for c in checks)", "status = \"PASS\" if False"),
 ("selfcheck: warnings never reported", SY, "else (\"WARN\" if any(c[\"status\"] == \"WARN\" for c in checks) else \"PASS\")", "else \"PASS\""),
 ("selfcheck: simulated flag not compared", SY, "bool(s.state()[\"simulated\"]) == (s.source == DataSource.SIMULATED)", "True"),
 ("selfcheck: profile count not checked", SY, "len(s.store.ids()) >= 1", "True"),
 ("info: wrong source reported", SY, "\"source\": s.source.name,", "\"source\": \"SIMULATED\","),
 ("system: unknown endpoint answers 200", SY, "raise ServiceError(\"not_found\", \"unknown system endpoint", "return {}  # raise ServiceError(\"not_found\", \"unknown system endpoint"),
]
