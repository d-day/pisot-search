"""For tests: the nodes of the example cluster files, as if they were real ones, with no other list of nodes read.

    with example_nodes.only(module.node_facts):
        ...                                  # node_facts.nodes() now answers from cluster/ops/clusters/*.env.example
"""
import contextlib
import os
import shutil
import tempfile
from unittest import mock

CLUSTERS = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'ops', 'clusters')
NODE_OF = {'gcp-central': 'gcs-cent1'}           # the one example file not named after its node


@contextlib.contextmanager
def only(node_facts):
    with tempfile.TemporaryDirectory() as d:
        for f in os.listdir(CLUSTERS):
            if f.endswith('.env.example'):
                name = f[:-len('.env.example')]
                shutil.copy(os.path.join(CLUSTERS, f), os.path.join(d, NODE_OF.get(name, name) + '.env'))
        real = node_facts.nodes
        none = os.path.join(d, 'no-list.json')
        # a caller that names its own list (path given, so no cluster files) still gets that list
        with mock.patch.object(node_facts, 'nodes', lambda path, clusters=None: real(none, d) if clusters else real(path)):
            yield
