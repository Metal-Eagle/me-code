"""These run in Home Assistant's own test environment, see README.md."""

import shutil
import sys
from pathlib import Path

import pytest

APP = Path(__file__).parent.parent / "t3_home_assistant_app"
sys.path.insert(0, str(APP))


@pytest.fixture
def hass_config_dir(tmp_path):
    shutil.copytree(APP / "integration", tmp_path / "custom_components")
    return str(tmp_path)


@pytest.fixture(autouse=True)
def _custom(enable_custom_integrations, socket_enabled):
    return


@pytest.fixture
def mock_bluetooth_adapters():
    """The test kit's own one needs one exact version of a library for Bluetooth, which is not used here."""
