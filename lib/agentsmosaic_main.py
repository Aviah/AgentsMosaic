"""Entry point of the agentsmosaic tool, started by ``bin/agentsmosaic``.

Python puts this file's folder first on the import path, which is where the
``agentsmosaic`` package lives.
"""

import sys

from agentsmosaic.cli import main

if __name__ == "__main__":
    sys.exit(main())
