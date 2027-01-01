"""For tests: keep them off this computer's real cluster files.

    with example_nodes.only(module.node_facts):
        ...                                  # node_facts.nodes() now answers from cluster/ops/clusters/*.env.example

    def setUpModule():
        example_nodes.no_real_files(wake.NF, wake.W)     # until the module's tests end, this computer has no nodes
"""
import contextlib
import os
import shutil
import tempfile
import unittest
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


def no_real_files(*modules):
    """For setUpModule: `clusters_dir()` in each of `modules` names an empty folder until the module's tests end, so a
    test gives the same answer on an operator's computer as in CI. A call that says where to look (home, ops_dir or
    environ given) still runs the real function."""
    empty = tempfile.TemporaryDirectory()
    unittest.addModuleCleanup(empty.cleanup)
    for m in modules:
        real = m.clusters_dir
        p = mock.patch.object(m, 'clusters_dir', lambda *a, real=real, **kw: real(*a, **kw) if a or kw else empty.name)
        p.start()
        unittest.addModuleCleanup(p.stop)
