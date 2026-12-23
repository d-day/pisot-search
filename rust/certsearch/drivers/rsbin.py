"""Shared by the rs_*.py drivers: one call of the certsearch binary per job.
The binary is $CERTSEARCH, or the file `certsearch` next to this script."""
import json, os, subprocess
BIN = os.environ.get('CERTSEARCH') or os.path.join(os.path.dirname(os.path.abspath(__file__)), 'certsearch')


def call(args):
    """runs the binary; returns (last line of stdout parsed as JSON or None, error text or None)"""
    try:
        p = subprocess.run([BIN] + [str(x) for x in args], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    except OSError as ex:
        return None, 'certsearch not started: %r' % (ex,)
    out = None
    lines = [l for l in p.stdout.splitlines() if l.strip()]
    if lines:
        try:
            out = json.loads(lines[-1])
        except ValueError:
            out = None
    if p.returncode != 0 or out is None:
        return out, ('certsearch exit %s: %s' % (p.returncode, p.stderr.strip()[-300:]))[:400]
    return out, None


def gl(groups):
    return ','.join(groups) or '-'


def save(resfile, res):
    json.dump(res, open(resfile + '.tmp', 'w'))
    os.replace(resfile + '.tmp', resfile)
