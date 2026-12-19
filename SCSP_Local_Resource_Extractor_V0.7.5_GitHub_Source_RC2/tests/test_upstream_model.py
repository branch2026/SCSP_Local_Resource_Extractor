import sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'source/upstream'))
from test_scsp_model_export import ModelExportTests
