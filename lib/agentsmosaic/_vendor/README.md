# Bundled third-party code

This folder holds the one library the tool needs beyond Python's standard
library, so that a call to the tool needs no install step and no network.

## PyYAML

- Version: 6.0.5
- Location: `yaml/`, the pure-Python package copied unchanged from the PyYAML
  wheel on PyPI.
- Left out: `cyaml.py` and the compiled `_yaml` extension. PyYAML falls back
  to its pure-Python reader and writer when they are missing.
- License: MIT, in `yaml/LICENSE`.
- Used: only `yaml.safe_load` and `yaml.safe_dump`.

## Updating

Raise the `pyyaml` version in the `dev` group of `pyproject.toml`, run
`uv sync`, then from the repo root:

    rm -r lib/agentsmosaic/_vendor/yaml
    mkdir lib/agentsmosaic/_vendor/yaml
    cp .venv/lib/python3.14/site-packages/yaml/*.py lib/agentsmosaic/_vendor/yaml/
    rm lib/agentsmosaic/_vendor/yaml/cyaml.py
    cp .venv/lib/python3.14/site-packages/pyyaml-*.dist-info/licenses/LICENSE lib/agentsmosaic/_vendor/yaml/

Record the new version above and run the tests.
