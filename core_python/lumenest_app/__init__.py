"""Lumenest PC application (Phase 4): simulator + backend service + REST server.

Built ON TOP of the tested Phase-3 package `lumenest`. It does not modify it and re-implements none of its logic:
validation, tilt, calibration, compensation, dose and alerts all run inside `lumenest.engine.LumenestEngine`.
"""
APP_VERSION = "1.0.0"
API_VERSION = 1
