import os
import tempfile

import pytest

_TMP = tempfile.mkdtemp(prefix="parallax-test-")
os.environ["PARALLAX_DATA"] = _TMP  # set before any parallax import touches the store


@pytest.fixture(scope="session")
def crossing():
    from parallax import synth

    return synth.ingest_scene("crossing")


@pytest.fixture(scope="session")
def crossing_run(crossing):
    from parallax import runs

    return runs.execute(runs.RunSpec(video_id=crossing["id"], model_id="blob-synthetic", tracker="sort"))
