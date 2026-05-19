"""
Team 55 members:
Jianhao Zhang - 1584055  
Yuxuan Chen - 1649878  
Rui Fang - 1630650  
Shuyang Liu - 1468518
"""
import sys
from pathlib import Path

import pytest
from flask import Flask


PROJECT_ROOT = Path(__file__).resolve().parents[1]
FUNCTIONS_DIR = PROJECT_ROOT / "backend" / "fission" / "functions"

# Tests import Fission handler files as plain Python modules, so the functions
# directory is added explicitly instead of depending on a deployed Fission env.
sys.path.insert(0, str(FUNCTIONS_DIR))


@pytest.fixture
def app():
    flask_app = Flask(__name__)
    flask_app.config.update(TESTING=True)
    return flask_app
