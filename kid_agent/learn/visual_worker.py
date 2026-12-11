"""Install the network backstop before replacing this wrapper with the offline Node renderer."""
import os
import sys

from ..player.isolation import restrict_network

if __name__ == '__main__':
    node, script = sys.argv[1:]
    restrict_network()
    os.execv(node, [node, '--disable-warning=ExperimentalWarning', '--max-old-space-size=96', script])
