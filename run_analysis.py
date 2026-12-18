"""Run the E1/E2/E3 pipelines:  python run_analysis.py demo   |   python run_analysis.py e1 <file> --source real"""
import os, sys
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "core_python"))
from lumenest_analysis.__main__ import main
if __name__ == "__main__":
    sys.exit(main())
