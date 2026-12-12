"""Install the network backstop before replacing this wrapper with the offline Node renderer."""
import os
from pathlib import Path
import sys

if __name__ == '__main__':
    # Installed runtimes contain dependencies, not Kid Agent. Load only from
    # this worker's release, never from its private working directory.
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
    from kid_agent.player.isolation import restrict_network

    node, script = sys.argv[1:]
    restrict_network()
    os.execv(node, [node, '--disable-warning=ExperimentalWarning', '--max-old-space-size=96', script])
