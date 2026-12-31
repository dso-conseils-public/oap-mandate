import copy
import subprocess
import sys

import pytest
import yaml

from hooks_support import CONFIG, PREPARE


@pytest.fixture(scope="session")
def make_config(tmp_path_factory):
    """Configuration d'installation produite par le vrai script de preparation (mode, release, release OAP)."""

    folder = tmp_path_factory.mktemp("configs")
    cache = {}

    def build(mode="mock", release="", oap_release=""):
        key = (mode, release, oap_release)
        if key not in cache:
            output = folder / f"config-{len(cache)}.yaml"
            command = [sys.executable, str(PREPARE),
                       "--input-path", str(CONFIG), "--output-path", str(output), "--mode", mode]
            if release:
                command += ["--release", release]
            if oap_release:
                command += ["--oap-release", oap_release]
            if mode == "real":
                command += ["--vcfa-url", "https://vcfa.example.com", "--vcfa-org", "acme"]
            subprocess.run(command, check=True, capture_output=True, text=True)
            cache[key] = yaml.safe_load(output.read_text(encoding="utf-8"))
        return copy.deepcopy(cache[key])

    return build
