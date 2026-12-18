"""Start the Lumenest dashboard:  python run_dashboard.py   (open http://127.0.0.1:8765/)"""
import os, sys
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "core_python"))
from lumenest_app.__main__ import main
if __name__ == "__main__":
    sys.exit(main())
