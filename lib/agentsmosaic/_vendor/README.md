# Bundled third-party code

This folder holds the one library the tool needs beyond Python's standard
library, so that users need nothing but `python3`.

## PyYAML

- Expected location: `yaml/` in this folder (the pure-Python package, the
  contents of `lib/yaml/` from the PyYAML source distribution).
- License: MIT. Keep its `LICENSE` file next to the package as `yaml/LICENSE`.
- Only `yaml.safe_load` and `yaml.safe_dump` are used.

Status: **not bundled yet.** Until it is, the tool falls back to a PyYAML
installed in the running Python, and fails with a clear message if there is
none.

To bundle it, from the plugin's root, with a development environment that
has PyYAML installed:

    python -c "import yaml, shutil, pathlib; shutil.copytree(pathlib.Path(yaml.__file__).parent, 'lib/agentsmosaic/_vendor/yaml', ignore=shutil.ignore_patterns('__pycache__', '*.so', '*.pyd'))"

Then add PyYAML's LICENSE file as `lib/agentsmosaic/_vendor/yaml/LICENSE` and
record the bundled version here.
