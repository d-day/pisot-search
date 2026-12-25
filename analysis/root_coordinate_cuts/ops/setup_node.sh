# setup_node.sh - first script to run on a node (node_do.sh <cluster> up setup_node.sh).
# Installs numpy and scipy into ~/t14run/lib only (no system packages, nothing under the pisot service).
set -e
cd ~/t14run
echo "python: $(python3 --version)  cores: $(nproc)  load: $(cut -d' ' -f1-3 /proc/loadavg)  disk free: $(df -h ~ | tail -1 | awk '{print $4}')"
if ! python3 -c "import sys; sys.path.insert(0, '$HOME/t14run/lib'); import numpy, scipy" 2>/dev/null; then
  mkdir -p lib piptmp
  if python3 -m pip --version >/dev/null 2>&1; then python3 -m pip install -q --only-binary=:all: --target lib numpy scipy 2>&1 | tail -2
  else curl -sS https://bootstrap.pypa.io/get-pip.py -o get-pip.py && python3 get-pip.py --target piptmp -q 2>&1 | tail -1
       PYTHONPATH=piptmp python3 -m pip install -q --only-binary=:all: --target lib numpy scipy 2>&1 | tail -2; fi
fi
python3 -c "import sys; sys.path.insert(0, '$HOME/t14run/lib'); import numpy, scipy; print('numpy', numpy.__version__, 'scipy', scipy.__version__)"
mkdir -p t14cuts2/logs t14cuts2/out
sudo touch /var/lib/pisot/data/stay_up && echo "stay_up set: the node will not power off when idle until it is removed"
