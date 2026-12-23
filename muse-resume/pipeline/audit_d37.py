from stage1 import Case
from stage1_lp import SimplexEnum
import stage1_lp
for use_amgm in (True, False):
    for slack in (1e-6, 1e-9):
        stage1_lp.SLACK = slack
        case = Case('d37B', 37, 'B', [2,3,5,7,11,13])
        enum = SimplexEnum(case, use_amgm=use_amgm)
        out = enum.enumerate(time_budget=180, resume=False)
        print('amgm', use_amgm, 'slack', slack, {k:v for k,v in out.items() if k!='points'}, 'npoints', len(out['points']), flush=True)
