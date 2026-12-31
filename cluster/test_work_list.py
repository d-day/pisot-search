"""Tests for cluster/work_list.py against an in-memory fake of the low-level
DynamoDB client.  No network, no botocore, no third-party libraries.

The fake is FakeTable below: it subclasses FakeDynamo of
test_piece_store_dynamo.py (not edited) and adds what the work list needs:
items with several attributes, update_item with a ConditionExpression and an
UpdateExpression, and a count of the write and read units a call would use.

The expression evaluator handles ONLY the forms work_list.py sends:
  condition:  attribute_exists(#n), attribute_not_exists(#n), operand cmp operand
              (= < > <= >=), AND, OR, parentheses; operands are #names and :values
  update:     SET #n = operand | if_not_exists(#n, :v) [+ or - operand], ...
Anything else raises ValidationException, so a new form in work_list.py fails
here loudly instead of passing by accident.  As on the real table, a missing
attribute makes a comparison false, and a name or value that is declared but
not used is a ValidationException.

Run:  python -m unittest cluster.test_work_list -v
"""
import json, math, os, re, sys, threading, time, unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import work_list as wl  # noqa: E402
from piece_store import S3Transient  # noqa: E402
from piece_store_dynamo import DynamoPermanent, DynamoPieceStore, ItemTooLarge  # noqa: E402
from test_piece_store import FakeClientError  # noqa: E402
from test_piece_store_dynamo import FakeDynamo  # noqa: E402
from work_list import (ItemConflict, ListComplete, ListIncomplete, PayloadTooLarge,  # noqa: E402
                       WorkList)  # noqa: E402


# ---------------------------------------------------------------------------
# A small, honest evaluator for the expression forms in use.
class Invalid(FakeClientError):
    def __init__(self, why):
        super().__init__('ValidationException', 400)
        self.why = why

    def __str__(self):
        return f'ValidationException: {self.why}'


_TOK = re.compile(r'\s*(?:(<=|>=|<>|=|<|>|\(|\)|,|\+|-)|(#\w+)|(:\w+)|([A-Za-z_]\w*))')


def _tokens(text):
    out, pos = [], 0
    text = text.strip()
    while pos < len(text):
        m = _TOK.match(text, pos)
        if not m or m.end() == pos:
            raise Invalid(f'cannot read {text[pos:]!r}')
        pos = m.end()
        out.append(m.group(m.lastindex))
    return out


class Expr:
    """Parses one expression against an item (dict of attr -> {'S'|'N'|'B': v}
    or None) and the ExpressionAttributeNames/Values of the call."""
    KEYWORDS = {'and', 'or', 'attribute_exists', 'attribute_not_exists', 'if_not_exists', 'set'}

    def __init__(self, text, names, values, used=None):
        self.t, self.i = _tokens(text), 0
        self.names, self.values = names or {}, values or {}
        # DynamoDB checks "declared but unused" over ALL expressions of a call
        # together, so a call shares one pair of sets between its expressions.
        self.used_names, self.used_values = used or (set(), set())

    # token helpers
    def peek(self):
        return self.t[self.i] if self.i < len(self.t) else None

    def eat(self, want=None):
        tok = self.peek()
        if tok is None or (want is not None and tok.lower() != want):
            raise Invalid(f'expected {want!r}, got {tok!r}')
        self.i += 1
        return tok

    def done(self):
        if self.i != len(self.t):
            raise Invalid(f'unsupported syntax near {self.t[self.i]!r}')

    def name(self, tok):
        if not tok.startswith('#') or tok not in self.names:
            raise Invalid(f'attribute name {tok!r} is not a declared #name')
        self.used_names.add(tok)
        return self.names[tok]

    def value(self, tok):
        if tok not in self.values:
            raise Invalid(f'value {tok!r} is not declared')
        self.used_values.add(tok)
        return self.values[tok]

    def operand(self, item):
        tok = self.eat()
        if tok.startswith('#'):
            return (item or {}).get(self.name(tok))
        if tok.startswith(':'):
            return self.value(tok)
        raise Invalid(f'unsupported operand {tok!r}')

    def check_unused(self):
        if set(self.names) - self.used_names:
            raise Invalid(f'unused names {sorted(set(self.names) - self.used_names)}')
        if set(self.values) - self.used_values:
            raise Invalid(f'unused values {sorted(set(self.values) - self.used_values)}')

    # condition: or > and > atom
    def cond(self, item):
        v = self.cond_and(item)
        while self.peek() and self.peek().lower() == 'or':
            self.eat()
            r = self.cond_and(item)          # always parse, to mark names used
            v = v or r
        return v

    def cond_and(self, item):
        v = self.cond_atom(item)
        while self.peek() and self.peek().lower() == 'and':
            self.eat()
            r = self.cond_atom(item)
            v = v and r
        return v

    def cond_atom(self, item):
        tok = self.peek()
        if tok == '(':
            self.eat()
            v = self.cond(item)
            self.eat(')')
            return v
        if tok and tok.lower() in ('attribute_exists', 'attribute_not_exists'):
            self.eat()
            self.eat('(')
            attr = self.name(self.eat())
            self.eat(')')
            has = attr in (item or {})
            return has if tok.lower() == 'attribute_exists' else not has
        a = self.operand(item)
        op = self.eat()
        if op not in ('=', '<', '>', '<=', '>='):
            raise Invalid(f'unsupported comparison {op!r}')
        b = self.operand(item)
        if a is None or b is None:
            return False                     # a missing attribute compares false
        (ta, va), = a.items()
        (tb, vb), = b.items()
        if ta != tb:
            return False
        if ta == 'N':
            va, vb = int(va), int(vb)
        return {'=': va == vb, '<': va < vb, '>': va > vb,
                '<=': va <= vb, '>=': va >= vb}[op]

    # update: SET a = expr, b = expr
    def update(self, item):
        """SET a = expr, ... and ADD a :numberset, ... clauses, in any order.
        ADD works on number sets only (union), the one form work_list.py uses."""
        sets, seen = {}, set()
        while self.peek() is not None:
            clause = self.eat().lower()
            if clause not in ('set', 'add') or clause in seen:
                raise Invalid(f'unsupported or repeated update clause {clause!r}')
            seen.add(clause)
            while True:
                attr = self.name(self.eat())
                if clause == 'set':
                    self.eat('=')
                    sets[attr] = self.arith(item)
                else:
                    val = self.operand(item)
                    if val is None or list(val) != ['NS']:
                        raise Invalid('ADD is supported for number sets only')
                    have = (item or {}).get(attr)
                    if have is not None and list(have) != ['NS']:
                        raise Invalid('ADD to a non-set attribute')
                    merged = set((have or {'NS': []})['NS']) | set(val['NS'])
                    sets[attr] = {'NS': sorted(merged, key=int)}
                if self.peek() == ',':
                    self.eat()
                    continue
                break
        self.done()
        return sets

    def term(self, item):
        if self.peek() and self.peek().lower() == 'if_not_exists':
            self.eat()
            self.eat('(')
            attr = self.name(self.eat())
            self.eat(',')
            dflt = self.operand(item)
            self.eat(')')
            return (item or {}).get(attr, dflt)
        v = self.operand(item)
        if v is None:
            raise Invalid('operand has no value')
        return v

    def arith(self, item):
        v = self.term(item)
        while self.peek() in ('+', '-'):
            op = self.eat()
            w = self.term(item)
            if 'N' not in v or 'N' not in w:
                raise Invalid('arithmetic needs numbers')
            n = int(v['N']) + int(w['N']) if op == '+' else int(v['N']) - int(w['N'])
            v = {'N': str(n)}
        return v


def evaluate(cond, item, names, values, used=None):
    e = Expr(cond, names, values, used)
    r = e.cond(item)
    e.done()
    if used is None:
        e.check_unused()
    return r


def apply_update(text, item, names, values, used=None):
    e = Expr(text, names, values, used)
    sets = e.update(item)
    if used is None:
        e.check_unused()
    return sets


def check_all_used(names, values, used):
    e = Expr('', names, values, used)
    e.check_unused()


# ---------------------------------------------------------------------------
def size_of(row):
    n = 0
    for k, v in row.items():
        (t, x), = v.items()
        n += len(k) + (len(x) if t in ('S', 'N', 'B') else 0)
    return n


class FakeTable(FakeDynamo):
    """FakeDynamo with multi-attribute items, update_item, and unit counting.
    wu / ru: write and read units a call would use (1 per KB written, rounded
    up; 1 per 4 KB read, rounded up, at least 1).  A failed conditional write
    counts the size of the existing item, at least 1: an ASSUMPTION about the
    real table, not something measured."""
    def __init__(self, page=1000, latency=0.0):   # the real page limit is 1 MB, not a count
        super().__init__(page=page, latency=latency)
        self.rows = {}                    # (pk, sk) -> {attr: {'S'|'N'|'B': v}}
        self.update_script = []
        self.ccf_retries = 0              # RetryAttempts put on every genuine condition failure
        self.updates = []                 # (pk, sk) per update_item call
        self.wu = 0
        self.ru = 0
        self.wu_by = {}                   # sk prefix -> write units

    @property
    def items(self):                      # FakeDynamo's name for the bytes view
        return {k: bytes(r['b']['B']) for k, r in self.rows.items() if 'b' in r}

    @items.setter
    def items(self, _):
        pass

    def _charge_w(self, key, row):
        units = max(1, math.ceil(size_of(row) / 1024)) if row else 1
        self.wu += units
        kind = key[1].split('/')[0]
        self.wu_by[kind] = self.wu_by.get(kind, 0) + units

    def put_item(self, TableName, Item, ConditionExpression=None, **kw):
        assert ConditionExpression == 'attribute_not_exists(pk)', ConditionExpression
        self._wait()
        key = (Item['pk']['S'], Item['sk']['S'])
        self.puts.append(key)
        step = self._next(self.put_script)
        if step not in ('lost', 'lost_sdk'):
            self._raise(step)
        with self.lock:
            if key in self.rows:
                self._charge_w(key, self.rows[key])
                raise self._ccf()
            self.rows[key] = {k: dict(v) for k, v in Item.items()}
            self._charge_w(key, self.rows[key])
        if step == 'lost':
            raise TimeoutError('reply lost after the write landed')
        if step == 'lost_sdk':
            # the call landed, its reply was lost, botocore resent it, and the
            # resend failed the condition against our own write
            raise RetriedError('ConditionalCheckFailedException', 400)
        return self._stamp({})

    def _ccf(self):
        if self.ccf_retries:
            e = RetriedError('ConditionalCheckFailedException', 400, self.ccf_retries)
        else:
            e = FakeClientError('ConditionalCheckFailedException', 400)
        self._stamp(e.response)
        return e

    def get_item(self, TableName, Key, ConsistentRead=None, **kw):
        assert ConsistentRead is True, 'reads must be strongly consistent'
        self._wait()
        key = (Key['pk']['S'], Key['sk']['S'])
        self.gets.append(key)
        if self.get_fail_all:
            raise TimeoutError('read timed out')
        self._raise(self._next(self.get_script))
        with self.lock:
            row = self.rows.get(key)
            self.ru += max(1, math.ceil(size_of(row) / 4096)) if row else 1
            return self._stamp({'Item': {k: dict(v) for k, v in row.items()}} if row else {})

    def query(self, TableName, KeyConditionExpression, ExpressionAttributeValues,
              ConsistentRead=None, ExclusiveStartKey=None, ExpressionAttributeNames=None,
              ProjectionExpression=None, **kw):
        assert ConsistentRead is True
        self._wait()
        self.queries.append(KeyConditionExpression)
        self._raise(self._next(self.query_script))
        names = ExpressionAttributeNames or {}
        pk = ExpressionAttributeValues[':p']['S']
        pre = ExpressionAttributeValues.get(':s', {}).get('S', '')
        assert KeyConditionExpression in ('#p = :p', '#p = :p AND begins_with(#s, :s)')
        assert names.get('#p') == 'pk' and (':s' not in ExpressionAttributeValues
                                            or names.get('#s') == 'sk')
        with self.lock:
            keys = sorted(k for k in self.rows if k[0] == pk and k[1].startswith(pre))
            if ExclusiveStartKey:
                after = (ExclusiveStartKey['pk']['S'], ExclusiveStartKey['sk']['S'])
                keys = [k for k in keys if k > after]
            chunk = keys[:self.page]
            out = []
            for k in chunk:
                row = {a: dict(v) for a, v in self.rows[k].items()}
                if ProjectionExpression:
                    keep = {names.get(t.strip(), t.strip()) for t in ProjectionExpression.split(',')}
                    row = {a: v for a, v in row.items() if a in keep}
                out.append(row)
            self.ru += max(1, math.ceil(sum(size_of(self.rows[k]) for k in chunk) / 4096))
        r = {'Items': out}
        if len(keys) > self.page:
            r['LastEvaluatedKey'] = {'pk': {'S': chunk[-1][0]}, 'sk': {'S': chunk[-1][1]}}
        return self._stamp(r)

    def update_item(self, TableName, Key, UpdateExpression, ConditionExpression=None,
                    ExpressionAttributeNames=None, ExpressionAttributeValues=None,
                    ReturnValues=None, **kw):
        self._wait()
        key = (Key['pk']['S'], Key['sk']['S'])
        self.updates.append(key)
        step = self._next(self.update_script)
        if step not in ('lost', 'lost_sdk'):
            self._raise(step)
        names, values = ExpressionAttributeNames, ExpressionAttributeValues
        with self.lock:
            old = self.rows.get(key)
            used = (set(), set())
            ok = (ConditionExpression is None
                  or evaluate(ConditionExpression, old, names, values, used))
            sets = apply_update(UpdateExpression, old, names, values, used)
            check_all_used(names, values, used)
            if not ok:
                self._charge_w(key, old)
                raise self._ccf()
            new = {k: dict(v) for k, v in (old or {'pk': {'S': key[0]}, 'sk': {'S': key[1]}}).items()}
            new.update(sets)
            self.rows[key] = new
            self._charge_w(key, new if not old else max(old, new, key=size_of))
        if step == 'lost':
            raise TimeoutError('reply lost after the write landed')
        if step == 'lost_sdk':
            raise RetriedError('ConditionalCheckFailedException', 400)
        r = {}
        if ReturnValues == 'ALL_NEW':
            r['Attributes'] = {k: dict(v) for k, v in new.items()}
        return self._stamp(r)

    # ---- the server's clock, for the skew guard -----------------------------
    node_clock = None
    date_override = None
    theta = 0.0
    rtt = 0.0

    def attach_clock(self, clock, theta=0.0, rtt=0.0):
        """Answer every call with an HTTP Date header.  The server's clock is
        the node's clock minus theta (theta > 0: the node is ahead); a call
        takes rtt seconds of node time, the header is written in the middle."""
        self.node_clock, self.theta, self.rtt = clock, theta, rtt
        self.date_override = None          # text to send instead of a real date

    def _wait(self):
        super()._wait()
        if self.node_clock is not None and self.rtt:
            self.node_clock.t += self.rtt / 2

    def _stamp(self, resp):
        """Put the Date header into a response (or an error's response)."""
        if self.node_clock is None:
            return resp
        import email.utils
        date = self.date_override
        if date is None:
            date = email.utils.formatdate(self.node_clock.t - self.theta, usegmt=True)
        if self.rtt:
            self.node_clock.t += self.rtt / 2
        resp.setdefault('ResponseMetadata', {}).setdefault('HTTPHeaders', {})['date'] = date
        return resp

    # convenience for tests
    def lease(self, pk, item_id):
        row = self.rows.get((pk, f'lease/{item_id}'))
        if not row:
            return None
        return {k: v[next(iter(v))] for k, v in row.items() if k not in ('pk', 'sk')}


class RetriedError(FakeClientError):
    """A ClientError after botocore resent the call: ResponseMetadata carries
    RetryAttempts, as the real client's does."""
    def __init__(self, code, status, retries=1):
        super().__init__(code, status)
        self.response['ResponseMetadata']['RetryAttempts'] = retries


class Recorder:
    """Passes calls to the fake and remembers which methods were asked for."""
    def __init__(self, inner):
        self.inner, self.methods = inner, set()

    def __getattr__(self, name):
        self.methods.add(name)
        return getattr(self.inner, name)


class Clock:
    """Wall clock `t` and monotonic clock `mono()`.  Setting `t` moves both
    (time passing); jump_wall() moves only the wall clock (an NTP step)."""
    def __init__(self, t=1_000_000.0):
        self.t = t
        self.stepped = 0.0

    def __call__(self):
        return self.t

    def mono(self):
        return self.t - self.stepped

    def jump_wall(self, dt):
        self.t += dt
        self.stepped += dt


LIST = 'sweep1'
PK = f'pieces/wl.{LIST}'


def make(n_items=0, fake=None, owner='n1/w1', clock=None, ns='', retries=5, **kw):
    f = fake or FakeTable()
    store = DynamoPieceStore(client=f, host='h', backoff=0, retries=retries, namespace=ns)
    clock = clock or Clock()
    w = WorkList(store, LIST, owner, clock=clock, mono=clock.mono, rng=kw.pop('rng', None), **kw)
    if n_items:
        w.add_items({f'i{k:03d}': {'k': k} for k in range(n_items)})
    return w, f, clock


def other(w, owner):
    """Another worker on the same table and clock."""
    return WorkList(w.store, w.list_id, owner, lease_s=w.lease_ms / 1000,
                    skew_s=w.skew_ms / 1000, clock=w.clock, mono=w.mono)


def counters_of(w):
    return {k: v for k, v in w.counters.items() if v}


# ---------------------------------------------------------------------------
class Evaluator(unittest.TestCase):
    N = {'#a': 'a', '#x': 'x', '#f': 'f'}

    def test_conditions(self):
        item = {'a': {'N': '2'}, 'x': {'N': '100'}}
        c = 'attribute_not_exists(#a) OR (#x < :cut AND attribute_not_exists(#f))'
        ok = lambda it, cut: evaluate(c, it, self.N, {':cut': {'N': str(cut)}})   # noqa: E731
        self.assertTrue(ok(None, 0))                 # no item: first clause
        self.assertTrue(ok(item, 101))
        self.assertFalse(ok(item, 100))              # strict <
        self.assertFalse(ok(dict(item, f={'N': '1'}), 10 ** 9))   # sealed
        self.assertFalse(ok({'a': {'N': '1'}}, 10 ** 9))          # missing x compares false

    def test_update(self):
        sets = apply_update('SET #a = if_not_exists(#a, :z) + :one, #x = :x', {'a': {'N': '4'}},
                            {'#a': 'a', '#x': 'x'},
                            {':z': {'N': '0'}, ':one': {'N': '1'}, ':x': {'N': '9'}})
        self.assertEqual(sets, {'a': {'N': '5'}, 'x': {'N': '9'}})
        sets = apply_update('SET #a = if_not_exists(#a, :z) + :one', None, {'#a': 'a'},
                            {':z': {'N': '0'}, ':one': {'N': '1'}})
        self.assertEqual(sets, {'a': {'N': '1'}})

    def test_add_unions_a_number_set(self):
        names, vals = {'#x': 'x', '#fs': 'fs'}, {':x': {'N': '0'}, ':s': {'NS': ['3']}}
        sets = apply_update('SET #x = :x ADD #fs :s', {'fs': {'NS': ['1', '3']}}, names, vals)
        self.assertEqual(sets, {'x': {'N': '0'}, 'fs': {'NS': ['1', '3']}})   # 3 was there
        sets = apply_update('SET #x = :x ADD #fs :s', None, names, vals)
        self.assertEqual(sets['fs'], {'NS': ['3']})
        with self.assertRaises(Invalid):
            apply_update('ADD #fs :s', {'fs': {'N': '1'}}, {'#fs': 'fs'}, {':s': {'NS': ['3']}})
        with self.assertRaises(Invalid):
            apply_update('SET #x = :x SET #x = :x', None, {'#x': 'x'}, {':x': {'N': '1'}})

    def test_refuses_what_it_does_not_know(self):
        for bad in ('#a <> :v', 'contains(#a, :v)', 'size(#a) > :v', 'a = :v', '#a = :v AND'):
            with self.assertRaises(Invalid, msg=bad):
                evaluate(bad, {'a': {'N': '1'}}, {'#a': 'a'}, {':v': {'N': '1'}})
        with self.assertRaises(Invalid):
            apply_update('REMOVE #a', None, {'#a': 'a'}, {})
        with self.assertRaises(Invalid):
            apply_update('ADD #a :v', None, {'#a': 'a'}, {':v': {'N': '1'}})

    def test_unused_names_and_values_are_invalid(self):
        with self.assertRaises(Invalid):
            evaluate('#a = :v', {'a': {'N': '1'}}, {'#a': 'a', '#x': 'x'}, {':v': {'N': '1'}})
        with self.assertRaises(Invalid):
            evaluate('#a = :v', {'a': {'N': '1'}}, {'#a': 'a'},
                     {':v': {'N': '1'}, ':w': {'N': '2'}})


class FakeSelfCheck(unittest.TestCase):
    def test_update_is_atomic_and_conditional(self):
        f = FakeTable()
        kw = dict(Key={'pk': {'S': 'p'}, 'sk': {'S': 's'}}, UpdateExpression='SET #a = :v',
                  ConditionExpression='attribute_not_exists(#a)',
                  ExpressionAttributeNames={'#a': 'a'}, ExpressionAttributeValues={':v': {'N': '1'}})
        f.update_item(TableName='t', **kw)
        with self.assertRaises(FakeClientError) as cm:
            f.update_item(TableName='t', **kw)
        self.assertEqual(cm.exception.response['Error']['Code'], 'ConditionalCheckFailedException')

    def test_no_delete_in_the_fake(self):
        self.assertFalse(hasattr(FakeTable(), 'delete_item'))
        self.assertFalse(hasattr(FakeTable(), 'batch_write_item'))


# ---------------------------------------------------------------------------
class AddItems(unittest.TestCase):
    def test_writes_items_and_reads_them_back(self):
        w, f, _ = make()
        self.assertEqual(w.add_items({'a': {'t': 14}, 'b': {'t': 15}}), {'written': 2, 'same': 0})
        self.assertEqual(w.items(refresh=True), {'a': {'t': 14}, 'b': {'t': 15}})
        self.assertEqual(sorted(sk for pk, sk in f.rows if pk == PK),
                         ['item/a', 'item/b', 'manifest/list'])

    def test_idempotent(self):
        w, f, _ = make()
        pairs = [(f'i{k}', {'k': k}) for k in range(5)]
        w.add_items(pairs)
        before = ({k: json.dumps(v, default=str, sort_keys=True) for k, v in f.rows.items()},
                  len(f.puts), f.wu)
        r = w.add_items(pairs)
        self.assertEqual(r, {'written': 0, 'same': 5})
        after = ({k: json.dumps(v, default=str, sort_keys=True) for k, v in f.rows.items()},
                 len(f.puts), f.wu)
        self.assertEqual(before, after)                  # nothing written, no unit spent
        # the list is complete: one more id is not "the same list" any more
        with self.assertRaises(ListComplete):
            w.add_items(pairs + [('i9', {'k': 9})])
        self.assertEqual(len(f.puts), before[1])

    def test_refuses_changed_payload_and_writes_nothing(self):
        w, f, _ = make()
        w.add_items({'a': {'v': 1}})
        n = len(f.puts)
        with self.assertRaises(ItemConflict):
            w.add_items({'new': {'v': 0}, 'a': {'v': 2}})
        self.assertEqual(len(f.puts), n)                 # not even the new id
        self.assertEqual(w.items(refresh=True), {'a': {'v': 1}})

    def test_conflict_found_by_the_write_itself(self):
        """Another node wrote the id between our read and our write."""
        w, f, _ = make()
        w2 = other(w, 'n2/w1')
        real = w.items

        def stale(refresh=False):                        # our read saw an empty list
            real(refresh)
            return {}
        w.items = stale
        w2.add_items({'a': {'v': 1}})
        with self.assertRaises(ItemConflict):
            w.add_items({'a': {'v': 2}})
        w.items = real
        self.assertEqual(w.add_items({'a': {'v': 1}}), {'written': 0, 'same': 1})

    def test_check_id_refuses_a_trailing_newline(self):
        for bad in ('a\n', '\n', 'a\nb', ' a', ''):
            with self.subTest(bad), self.assertRaises(ValueError):
                wl.check_id('item id', bad)
        self.assertEqual(wl.check_id('item id', 'a-1.b_2'), 'a-1.b_2')

    def test_payload_cap_and_ids(self):
        w, f, _ = make()
        with self.assertRaises(PayloadTooLarge):
            w.add_items({'a': {'pad': 'x' * (wl.MAX_PAYLOAD_BYTES + 1)}})
        self.assertEqual(f.puts, [])
        w.add_items({'ok': {'pad': 'x' * (wl.MAX_PAYLOAD_BYTES - 20)}})
        for bad in ('', 'a/b', 'a b', 'x' * 129, 'a\n', '\n'):
            with self.assertRaises(ValueError):
                w.add_items({bad: {}})
        with self.assertRaises(ValueError):
            w.add_items([('d', {}), ('d', {})])

    def test_throttled_put_is_retried(self):
        w, f, _ = make()
        f.put_script = ['throttle', 'throttle']
        self.assertEqual(w.add_items({'a': {}}), {'written': 1, 'same': 0})
        self.assertEqual(w.counters['throttled'], 2)

    def test_lost_reply_is_read_back(self):
        w, f, _ = make()
        f.put_script = ['lost']
        self.assertEqual(w.add_items({'a': {'v': 1}}), {'written': 1, 'same': 0})
        self.assertEqual(len([k for k in f.puts if k[1].startswith('item/')]), 1)   # not twice


class Claim(unittest.TestCase):
    def test_claim_open_item(self):
        w, f, clock = make(1)
        lease = w.claim('i000')
        self.assertEqual((lease.item_id, lease.owner, lease.attempt), ('i000', 'n1/w1', 1))
        self.assertEqual(lease.expires_ms, int(clock.t * 1000) + 900_000)
        row = f.lease(PK, 'i000')
        self.assertEqual((row['o'], row['a'], row['x']), ('n1/w1', '1', str(lease.expires_ms)))
        self.assertNotIn('f', row)

    def test_second_claim_is_refused_while_the_lease_lives(self):
        w, f, clock = make(1)
        w2 = other(w, 'n2/w1')
        self.assertIsNotNone(w.claim('i000'))
        self.assertEqual(w2.try_claim('i000'), (None, 'held'))
        clock.t += 900 + 59                              # expired, inside the margin
        self.assertEqual(w2.try_claim('i000'), (None, 'held'))
        self.assertEqual(f.lease(PK, 'i000')['a'], '1')  # the lease was not touched

    def test_exactly_one_of_many_threads_wins(self):
        for round_ in range(6):
            # odd rounds: every call takes a moment, so the threads really interleave
            w, f, clock = make(1, fake=FakeTable(latency=0.002 if round_ % 2 else 0.0))
            n = 16
            workers = [other(w, f'n{k}/w') for k in range(n)]
            bar = threading.Barrier(n)
            got = []

            def run(x):
                bar.wait()
                got.append(x.claim('i000'))
            ts = [threading.Thread(target=run, args=(x,)) for x in workers]
            for t in ts:
                t.start()
            for t in ts:
                t.join()
            wins = [g for g in got if g]
            self.assertEqual(len(wins), 1, round_)
            self.assertEqual(f.lease(PK, 'i000')['a'], '1')
            self.assertEqual(f.lease(PK, 'i000')['o'], wins[0].owner)
            self.assertEqual(sum(x.counters['claims_won'] for x in workers), 1)
            self.assertEqual(sum(x.counters['claims_lost'] for x in workers), n - 1)

    def test_expired_lease_is_taken_over_and_attempt_grows(self):
        w, f, clock = make(1)
        w2 = other(w, 'n2/w1')
        l1 = w.claim('i000')
        clock.t += 900 + 60 + 0.001                      # just past expiry + margin
        l2, why = w2.try_claim('i000')
        self.assertEqual((why, l2.attempt, l2.owner), ('takeover', 2, 'n2/w1'))
        self.assertEqual(f.lease(PK, 'i000')['o'], 'n2/w1')
        self.assertEqual((w2.counters['takeovers'], w2.counters['claims_won']), (1, 1))
        clock.t += 1000
        l3 = w.claim('i000')                             # the first owner may come back, too
        self.assertEqual(l3.attempt, 3)
        self.assertEqual(l1.attempt, 1)

    def test_margin_boundary(self):
        w, f, clock = make(1)
        w2 = other(w, 'n2/w1')
        w.claim('i000')
        clock.t += 960.0                                 # exactly expiry + margin: still held
        self.assertEqual(w2.try_claim('i000'), (None, 'held'))
        clock.t += 0.001
        self.assertEqual(w2.try_claim('i000')[1], 'takeover')

    def test_never_claims_an_item_with_a_result(self):
        w, f, clock = make(1)
        w2 = other(w, 'n2/w1')
        lease = w.claim('i000')
        self.assertEqual(w.finish(lease, {'ok': 1}, complete=True), 'written')
        self.assertIn('f', f.lease(PK, 'i000'))          # sealed
        for dt in (0, 100, 5000, 10 ** 6):
            clock.t += dt
            self.assertIsNone(w2.claim('i000'))
            self.assertIsNone(w.claim('i000'))
        self.assertEqual(f.lease(PK, 'i000')['a'], '1')

    def test_result_without_seal_is_found_by_the_next_claim(self):
        """finish wrote the result and died before the seal."""
        w, f, clock = make(1)
        w2 = other(w, 'n2/w1')
        lease = w.claim('i000')
        rec = json.dumps({'item': 'i000', 'attempt': 1, 'owner': 'n1/w1', 'result': 1}).encode()
        self.assertEqual(w.store.put_if_absent(w._name('done', 'i000'), rec), 'written')
        clock.t += 2000
        self.assertEqual(w2.try_claim('i000'), (None, 'done'))
        self.assertEqual(w2.counters['healed'], 1)
        self.assertEqual(w2.counters['claims_won'], 0)
        self.assertIn('f', f.lease(PK, 'i000'))
        self.assertEqual(w2.try_claim('i000'), (None, 'held'))
        self.assertEqual(w.status()['i000'].state, 'done')
        self.assertFalse(w.renew(lease))

    def test_claim_survives_a_lost_reply(self):
        w, f, _ = make(1)
        f.update_script = ['lost']                       # landed, reply lost
        lease = w.claim('i000')
        self.assertEqual(lease.attempt, 1)
        self.assertEqual(f.lease(PK, 'i000')['a'], '1')  # attempt not counted twice
        self.assertEqual(len(f.updates), 1)
        self.assertEqual(w.counters['claims_won'], 1)

    def test_claim_retries_a_server_error_that_did_not_land(self):
        w, f, _ = make(1)
        f.update_script = ['5xx', 'timeout']
        lease = w.claim('i000')
        self.assertEqual(lease.attempt, 1)
        self.assertEqual(len(f.updates), 3)

    def test_unknown_item_id_is_refused(self):
        w, f, _ = make(1)
        with self.assertRaises(ValueError):
            w.claim('bad/id')


class RenewFinish(unittest.TestCase):
    def test_owner_renew_extends(self):
        w, f, clock = make(1)
        lease = w.claim('i000')
        first = lease.expires_ms
        clock.t += 300
        self.assertTrue(w.due(lease))
        self.assertTrue(w.renew(lease))
        self.assertEqual(lease.expires_ms, first + 300_000)
        self.assertEqual(f.lease(PK, 'i000')['x'], str(first + 300_000))
        self.assertEqual(f.lease(PK, 'i000')['a'], '1')
        self.assertFalse(lease.lost)
        self.assertEqual(w.counters['renewals'], 1)

    def test_renew_after_expiry_still_works_if_nobody_took_over(self):
        w, f, clock = make(1)
        lease = w.claim('i000')
        clock.t += 5000
        self.assertTrue(w.renew(lease))

    def test_stale_owner_cannot_renew_after_takeover(self):
        w, f, clock = make(1)
        w2 = other(w, 'n2/w1')
        stale = w.claim('i000')
        clock.t += 1000
        fresh = w2.claim('i000')
        self.assertFalse(w.renew(stale))
        self.assertTrue(stale.lost)
        self.assertFalse(w.trusted(stale))
        self.assertEqual((w.counters['lost_leases'], w.counters['renewals']), (1, 0))
        row = f.lease(PK, 'i000')
        self.assertEqual((row['o'], row['a'], row['x']), ('n2/w1', '2', str(fresh.expires_ms)))
        self.assertTrue(w2.renew(fresh))                 # the new owner is unharmed

    def test_same_owner_name_with_an_old_attempt_is_also_refused(self):
        """The fencing token is the attempt, not only the name."""
        w, f, clock = make(1)
        old = w.claim('i000')
        clock.t += 1000
        new = w.claim('i000')                            # same owner name, attempt 2
        self.assertEqual(new.attempt, 2)
        self.assertFalse(w.renew(old))
        self.assertTrue(w.renew(new))

    def test_renew_also_checks_the_owner_name(self):
        """The attempt number alone identifies a claim, so this cannot happen through
        the API; it can after a hand repair of the table.  The owner check is the
        second lock on the same door."""
        w, f, _ = make(1)
        lease = w.claim('i000')
        f.rows[(PK, 'lease/i000')]['o'] = {'S': 'someone-else'}
        self.assertFalse(w.renew(lease))
        self.assertTrue(lease.lost)

    def test_release_gives_the_item_back_at_once(self):
        w, f, clock = make(1)
        w2 = other(w, 'n2/w1')
        lease = w.claim('i000')
        self.assertTrue(w.release(lease))
        self.assertEqual(f.lease(PK, 'i000')['x'], '0')
        l2 = w2.claim('i000')
        self.assertEqual(l2.attempt, 2)
        self.assertFalse(w.release(lease))               # no longer ours

    def test_trusted_and_due(self):
        w, f, clock = make(1)
        lease = w.claim('i000')
        self.assertFalse(w.due(lease))
        self.assertTrue(w.trusted(lease))
        clock.t += 300
        self.assertTrue(w.due(lease))
        clock.t += 300 + 1
        self.assertFalse(w.trusted(lease))               # unconfirmed for over 2/3 of 900 s
        self.assertTrue(w.renew(lease))
        self.assertTrue(w.trusted(lease))

    def test_finish_is_write_once(self):
        w, f, clock = make(1)
        w2 = other(w, 'n2/w1')
        a = w.claim('i000')
        clock.t += 1000
        b = w2.claim('i000')
        self.assertEqual(w.finish(a, {'who': 'a'}, program={'commit': 'c1'}, complete=True), 'written')
        self.assertEqual(w2.finish(b, {'who': 'b'}, complete=True), 'exists')
        rec = w.read_result('i000')
        self.assertEqual(rec['result'], {'who': 'a'})
        self.assertEqual((rec['owner'], rec['attempt'], rec['item'], rec['list']),
                         ('n1/w1', 1, 'i000', LIST))
        self.assertEqual(rec['program'], {'commit': 'c1'})
        self.assertIn('finished_ms', rec)
        self.assertEqual((w.counters['finish_written'], w2.counters['finish_exists']), (1, 1))
        self.assertEqual(len([p for p in f.puts if p[1] == 'done/i000']), 2)

    def test_finish_twice_by_the_same_worker(self):
        w, f, _ = make(1)
        lease = w.claim('i000')
        self.assertEqual(w.finish(lease, {'v': 1}, complete=True), 'written')
        self.assertEqual(w.finish(lease, {'v': 2}, complete=True), 'exists')
        self.assertEqual(w.read_result('i000')['result'], {'v': 1})

    def test_finish_by_a_worker_that_lost_its_lease_is_first_come(self):
        w, f, clock = make(1)
        w2 = other(w, 'n2/w1')
        a = w.claim('i000')
        clock.t += 1000
        b = w2.claim('i000')
        self.assertFalse(w.renew(a))
        self.assertEqual(w.finish(a, 'late', complete=True), 'written')      # first result wins, even if stale
        self.assertEqual(w2.finish(b, 'later', complete=True), 'exists')
        row, = w.audit(verify_pointers=True)['rows']
        self.assertEqual((row['attempt'], row['last_attempt'], row['superseded']), (1, 2, True))

    def test_finish_lost_reply_is_read_back(self):
        w, f, _ = make(1)
        lease = w.claim('i000')
        f.put_script = ['lost']
        self.assertEqual(w.finish(lease, {'v': 1}, complete=True), 'written')
        self.assertEqual(len([p for p in f.puts if p[1] == 'done/i000']), 1)

    def test_finish_when_the_seal_cannot_be_written(self):
        w, f, clock = make(1)
        lease = w.claim('i000')
        f.update_script = ['timeout'] * 5
        self.assertEqual(w.finish(lease, {'v': 1}, complete=True), 'written')
        self.assertEqual(w.counters['seal_failed'], 1)
        self.assertNotIn('f', f.lease(PK, 'i000'))
        self.assertEqual(w.status()['i000'].state, 'leased')     # the seal is what status reads
        self.assertEqual(w.status(deep=True)['i000'].state, 'done')   # the done record rules
        self.assertEqual(w.counts(deep=True)['done'], 1)

    def test_result_too_large_is_refused_and_nothing_is_written(self):
        w, f, _ = make(1)
        lease = w.claim('i000')
        with self.assertRaises(ItemTooLarge):
            w.finish(lease, {'pad': 'x' * 450_000}, complete=True)
        self.assertFalse([k for k in f.rows if k[1].startswith('done/')])
        self.assertNotIn('f', f.lease(PK, 'i000'))
        self.assertTrue(w.renew(lease))                  # still ours; a small result may follow
        self.assertEqual(w.finish(lease, {'file': {'uri': 'x', 'bytes': 1, 'sha256': '0' * 64}}, complete=True),
                         'written')

    def test_result_just_under_the_limit_fits(self):
        w, f, _ = make(1)
        lease = w.claim('i000')
        self.assertEqual(w.finish(lease, {'pad': 'x' * 399_000}, complete=True), 'written')


class Errors(unittest.TestCase):
    def test_throttle_is_retried_then_works(self):
        w, f, _ = make(1)
        f.update_script = ['throttle', 'throttle2']
        pb = w.store.pushback()
        lease = w.claim('i000')
        self.assertEqual(lease.attempt, 1)
        self.assertEqual(w.counters['throttled'], 2)
        self.assertEqual(w.store.pushback() - pb, 2)

    def test_throttle_is_reported_when_retries_run_out(self):
        w, f, _ = make(1, retries=3)
        f.update_script = ['throttle'] * 3
        with self.assertRaises(S3Transient) as cm:
            w.claim('i000')
        self.assertNotIsInstance(cm.exception, DynamoPermanent)
        self.assertEqual(w.counters['throttled'], 3)
        self.assertEqual(len(f.updates), 3)
        self.assertIsNone(f.lease(PK, 'i000'))
        self.assertEqual(w.counters['claims_won'], 0)

    def test_throttled_renew_and_query_and_finish(self):
        w, f, _ = make(2)
        lease = w.claim('i000')
        f.update_script = ['throttle']
        self.assertTrue(w.renew(lease))
        f.query_script = ['throttle']
        self.assertEqual(len(w.list_open()), 1)
        f.put_script = ['throttle']
        self.assertEqual(w.finish(lease, 1, complete=True), 'written')
        self.assertEqual(w.counters['throttled'], 3)

    def test_finish_throttle_runs_out(self):
        w, f, _ = make(1, retries=2)
        lease = w.claim('i000')
        f.put_script = ['throttle'] * 2
        with self.assertRaises(S3Transient):
            w.finish(lease, 1, complete=True)
        self.assertFalse([k for k in f.rows if k[1].startswith('done/')])

    def test_permanent_errors_raise_at_once(self):
        for step in ('denied', 'notable', 'validation'):
            w, f, _ = make(1)
            f.update_script = [step]
            with self.assertRaises(DynamoPermanent):
                w.claim('i000')
            self.assertEqual(len(f.updates), 1)          # not retried
            self.assertIsNone(f.lease(PK, 'i000'))
        w, f, _ = make(1)
        f.query_script = ['denied']
        with self.assertRaises(DynamoPermanent):
            w.list_open()
        w, f, _ = make()
        f.put_script = ['denied']
        with self.assertRaises(S3Transient):             # DynamoPermanent is an S3Transient
            w.add_items({'a': {}})

    def test_5xx_on_a_query_is_retried(self):
        w, f, _ = make(3)
        f.query_script = ['5xx', 'timeout']
        self.assertEqual(len(w.list_open()), 3)


class NoDelete(unittest.TestCase):
    def test_a_whole_lifecycle_calls_no_delete_api(self):
        f = FakeTable(page=2)
        rec = Recorder(f)
        store = DynamoPieceStore(client=rec, host='h', backoff=0)
        clock = Clock()
        w = WorkList(store, LIST, 'n1/w1', clock=clock)
        w2 = WorkList(store, LIST, 'n2/w1', clock=clock)
        w.add_items({f'i{k}': {'k': k} for k in range(5)})
        a = w.claim_next()
        w.renew(a)
        w.release(a)
        clock.t += 5000
        b = w2.claim_next()
        w.finish(b, 1, complete=True)
        w.status(deep=True)
        w.audit(verify_pointers=True)
        w.list_open()
        self.assertTrue(rec.methods)
        self.assertLessEqual(rec.methods, {'put_item', 'get_item', 'query', 'update_item'})

    def test_a_delete_call_would_fail(self):
        rec = Recorder(FakeTable())
        with self.assertRaises(AttributeError):
            rec.delete_item(TableName='t', Key={})

    def test_the_source_names_no_delete_api(self):
        src = open(os.path.join(os.path.dirname(os.path.abspath(wl.__file__)), 'work_list.py')).read()
        self.assertIsNone(re.search(r'delete_item|DeleteItem|batch_write|BatchWrite|'
                                    r'transact_write|TransactWrite', src))


class Scan(unittest.TestCase):
    def test_one_worker_visits_every_item_once(self):
        w, f, clock = make(7, rng=__import__('random').Random(1))
        seen = [l.item_id for l in w.iter_claim()]
        self.assertEqual(sorted(seen), [f'i{k:03d}' for k in range(7)])
        self.assertEqual(len(set(seen)), 7)
        self.assertIsNone(w.claim_next())
        self.assertEqual(w.counts(), {'open': 0, 'leased': 7, 'expired': 0, 'done': 0})

    def test_lease_carries_the_payload(self):
        w, f, _ = make(3)
        lease = w.claim_next()
        self.assertEqual(lease.payload, {'k': int(lease.item_id[1:])})

    def test_open_items_come_before_expired_ones(self):
        w, f, clock = make(4)
        first = w.claim('i000')
        clock.t += 2000
        order = [l.item_id for l in w.iter_claim()]
        self.assertEqual(set(order[:3]), {'i001', 'i002', 'i003'})
        self.assertEqual(order[3], 'i000')
        self.assertEqual(first.attempt, 1)

    def test_finished_and_live_items_are_skipped(self):
        w, f, clock = make(4)
        w2 = other(w, 'n2/w1')
        a = w.claim('i000')
        w.finish(a, 1, complete=True)
        w2.claim('i001')
        got = [l.item_id for l in w.iter_claim()]
        self.assertEqual(sorted(got), ['i002', 'i003'])

    def test_random_start_differs_between_workers(self):
        starts = set()
        for seed in range(12):
            w, f, _ = make(30, rng=__import__('random').Random(seed))
            starts.add(w.claim_next().item_id)
        self.assertGreater(len(starts), 4)               # not all on item 1

    def test_concurrent_workers_cover_every_item_exactly_once(self):
        import random
        for round_ in range(4):
            w, f, clock = make(40, fake=FakeTable(latency=0.0005 if round_ % 2 else 0.0))
            workers = [WorkList(w.store, LIST, f'n{k}/w', clock=clock,
                                rng=random.Random(100 * round_ + k)) for k in range(8)]
            bar = threading.Barrier(len(workers))
            mine = {k: [] for k in range(len(workers))}

            def run(k):
                bar.wait()
                for lease in workers[k].iter_claim():
                    mine[k].append(lease.item_id)
            ts = [threading.Thread(target=run, args=(k,)) for k in range(len(workers))]
            for t in ts:
                t.start()
            for t in ts:
                t.join()
            every = [i for v in mine.values() for i in v]
            self.assertEqual(sorted(every), [f'i{k:03d}' for k in range(40)], round_)
            self.assertEqual(sum(x.counters['claims_won'] for x in workers), 40)
            self.assertEqual({r['a'] for r in map(lambda i: f.lease(PK, i), set(every))}, {'1'})

    def test_status_states_and_open_list(self):
        w, f, clock = make(5)
        w2 = other(w, 'n2/w1')
        a = w.claim('i000')
        w.finish(a, 1, complete=True)
        w.claim('i001')
        w2.claim('i002')
        clock.t += 2000
        st = w.status()
        self.assertEqual({i: s.state for i, s in st.items()},
                         {'i000': 'done', 'i001': 'expired', 'i002': 'expired',
                          'i003': 'open', 'i004': 'open'})
        self.assertEqual((st['i001'].owner, st['i001'].attempt), ('n1/w1', 1))
        self.assertEqual(sorted(w.list_open()), ['i001', 'i002', 'i003', 'i004'])
        lease = w2.claim('i001')
        self.assertEqual(w.status()['i001'].state, 'leased')
        self.assertEqual(w.status()['i001'].attempt, 2)
        self.assertEqual(lease.attempt, 2)

    def test_queries_page(self):
        f = FakeTable(page=2)
        w, f, _ = make(7, fake=f)
        self.assertGreater(len(f.queries), 3)
        self.assertEqual(len(w.items(refresh=True)), 7)
        for _ in w.iter_claim():
            pass
        self.assertEqual(len(w.status()), 7)
        self.assertEqual(w.counts()['leased'], 7)

    def test_a_failed_query_page_is_never_a_short_list(self):
        f = FakeTable(page=2)
        w, f, _ = make(6, fake=f, retries=2)
        for _ in w.iter_claim():                         # 6 lease records: 3 pages
            pass
        f.query_script = [None, '5xx', '5xx']            # second page keeps failing
        with self.assertRaises(S3Transient):
            w.list_open()


class Counters(unittest.TestCase):
    def test_counters_are_exact(self):
        w, f, clock = make(3)
        w2 = other(w, 'n2/w1')
        a = w.claim('i000')                              # won
        self.assertIsNone(w2.claim('i000'))              # w2: lost
        w.renew(a)                                       # renewal
        clock.t += 1500
        b = w2.claim('i000')                             # w2: takeover (won + takeover)
        self.assertFalse(w.renew(a))                     # w: lost lease
        self.assertEqual(w2.finish(b, 1, complete=True), 'written')
        self.assertEqual(w.finish(a, 2, complete=True), 'exists')
        f.update_script = ['throttle']
        c = w.claim('i001')                              # throttled once, then won
        self.assertTrue(w.release(c))
        self.assertEqual(counters_of(w), {'claims_won': 2, 'renewals': 1, 'lost_leases': 1,
                                          'finish_exists': 1, 'seals': 1, 'throttled': 1,
                                          'items_written': 3, 'manifests_written': 1,
                                          'releases': 1, 'skew_unknown': 4})
        self.assertEqual(counters_of(w2), {'claims_won': 1, 'claims_lost': 1, 'takeovers': 1,
                                           'finish_written': 1, 'seals': 1, 'skew_unknown': 2})

    def test_two_lists_do_not_meet_and_namespace_is_applied(self):
        f = FakeTable()
        w, _, clock = make(2, fake=f, ns='test-runs/r1')
        s2 = DynamoPieceStore(client=f, host='h', backoff=0, namespace='test-runs/r1')
        v = WorkList(s2, 'other', 'n1/w1', clock=clock)
        v.add_items({'i000': {'k': 'other'}})
        self.assertEqual(w.items(refresh=True), {'i000': {'k': 0}, 'i001': {'k': 1}})
        self.assertEqual(v.items(refresh=True), {'i000': {'k': 'other'}})
        self.assertIsNotNone(w.claim('i000'))
        self.assertIsNotNone(v.claim('i000'))            # its own lease, no clash
        self.assertEqual({pk for pk, _ in f.rows},
                         {f'test-runs/r1/pieces/wl.{LIST}', 'test-runs/r1/pieces/wl.other'})

    def test_check_arguments(self):
        f = FakeTable()
        store = DynamoPieceStore(client=f, host='h', backoff=0)
        for kw in ({'list_id': 'a/b', 'owner': 'o'}, {'list_id': 'a', 'owner': ''},
                   {'list_id': 'a', 'owner': 'o', 'lease_s': 0}):
            with self.assertRaises(ValueError):
                WorkList(store, **kw)


class Cost(unittest.TestCase):
    """Write units as the fake counts them (1 per KB rounded up).  These check
    the arithmetic of docs/SHARED_WORK_LIST.md for small records; they do not
    measure the real table."""
    def test_lease_traffic_is_one_unit_per_write(self):
        w, f, clock = make(1)
        base = f.wu                                      # the item and the manifest
        self.assertEqual(base, 2)
        lease = w.claim('i000')
        self.assertEqual(f.wu - base, 1)
        w.renew(lease)
        w.renew(lease)
        self.assertEqual(f.wu - base, 3)
        self.assertEqual(f.wu_by['lease'], 3)

    def test_result_costs_its_size_plus_one_seal(self):
        w, f, _ = make(1)
        lease = w.claim('i000')
        before = f.wu
        w.finish(lease, {'pad': 'x' * 20_000}, complete=True)
        record_kb = math.ceil(size_of(f.rows[(PK, 'done/i000')]) / 1024)
        self.assertEqual(record_kb, 20)                  # 20,000 bytes plus the wrapper, rounded up
        self.assertEqual(f.wu - before, record_kb + 1)

    def test_lost_claims_cost_a_unit_each(self):
        w, f, _ = make(1)
        w.claim('i000')
        before = f.wu
        for k in range(10):
            other(w, f'n{k}/w').claim('i000')
        self.assertEqual(f.wu - before, 10)

    def test_a_list_of_96_items_is_read_in_few_units(self):
        w, f, _ = make(96, ns='test-runs/run-0001')
        r0 = f.ru
        w.status()                                       # items cached by add_items
        self.assertLessEqual(f.ru - r0, 2)               # the manifest and an empty lease Query
        for l in list(w.iter_claim())[:96]:
            pass
        r1 = f.ru
        w.status()
        self.assertLessEqual(f.ru - r1, 4)               # 96 lease records, one page


class Audit(unittest.TestCase):
    def test_audit_makes_every_caller_choose_whether_to_read_the_pointed_to_objects(self):
        w, f, clock = make(1)
        with self.assertRaises(TypeError):
            w.audit()
        with self.assertRaises(TypeError):
            w.audit(True)                                # not positional either
        self.assertEqual(w.audit(verify_pointers=False)['gaps'], ['i000'])
        self.assertEqual(w.audit(verify_pointers=True)['gaps'], ['i000'])

    def test_audit_rows(self):
        w, f, clock = make(3)
        a = w.claim('i000')
        w.finish(a, 1, program={'commit': 'abc', 'binary_sha256': '0' * 64}, complete=True)
        b = w.claim('i001')
        rep = w.audit(verify_pointers=True)
        self.assertEqual(len(rep['rows']), 1)
        self.assertEqual(rep['gaps'], ['i001', 'i002'])    # no result yet = a gap
        r = rep['rows'][0]
        self.assertEqual((r['item'], r['owner'], r['attempt'], r['superseded'], r['sealed'],
                          r['complete']), ('i000', 'n1/w1', 1, False, True, True))
        self.assertEqual(r['program']['commit'], 'abc')
        self.assertEqual(b.attempt, 1)


class Manifest(unittest.TestCase):
    """The list is complete only when its manifest exists and matches."""
    def test_manifest_is_written_last_and_describes_the_items(self):
        w, f, _ = make()
        w.add_items({'a': {'v': 1}, 'b': {'v': 2}})
        rec = json.loads(f.items[(PK, 'manifest/list')])
        self.assertEqual((rec['v'], rec['n']), (1, 2))
        self.assertEqual(rec['sha256'], wl.digest_of({'a': {'v': 1}, 'b': {'v': 2}}))
        self.assertEqual(w.counters['manifests_written'], 1)
        self.assertEqual(f.puts[-1][1], 'manifest/list')          # after the last item

    def test_crash_midway_then_rerun_completes_the_list(self):
        w, f, _ = make()
        items = {f'i{k}': {'k': k} for k in range(6)}
        f.put_script = [None, None, None, 'denied']              # dies on the 4th item
        with self.assertRaises(DynamoPermanent):
            w.add_items(items)
        self.assertEqual(len([k for k in f.rows if k[1].startswith('item/')]), 3)
        self.assertNotIn((PK, 'manifest/list'), f.rows)
        # a half list must not look like a whole one, to this worker or to another
        for who in (w, other(w, 'n2/w1')):
            with self.assertRaises(ListIncomplete):
                who.claim('i0')
            with self.assertRaises(ListIncomplete):
                who.claim_next()
            with self.assertRaises(ListIncomplete):
                who.status()
        self.assertFalse([k for k in f.rows if k[1].startswith('lease/')])
        # the same call again finishes the job
        self.assertEqual(w.add_items(items), {'written': 3, 'same': 3})
        self.assertIn((PK, 'manifest/list'), f.rows)
        self.assertEqual(len(w.status()), 6)
        self.assertIsNotNone(other(w, 'n2/w1').claim('i0'))

    def test_claiming_before_the_manifest_is_refused(self):
        w, f, _ = make()
        for k in range(3):                                       # items written by hand, no manifest
            body = json.dumps({'id': f'i{k}', 'payload': {}}).encode()
            self.assertEqual(w.store.put_if_absent(w._name('item', f'i{k}'), body), 'written')
        for call in (lambda: w.claim('i0'), w.claim_next, w.status, w.counts, w.list_open,
                     lambda: w.audit(verify_pointers=True), lambda: list(w.iter_claim())):
            with self.assertRaises(ListIncomplete):
                call()
        self.assertEqual(f.updates, [])                          # no lease was written

    def test_manifest_mismatch_is_refused(self):
        w, f, _ = make(3)
        v = other(w, 'n2/w1')
        # an item that the manifest does not know about
        body = json.dumps({'id': 'rogue', 'payload': {}}).encode()
        w.store.put_if_absent(w._name('item', 'rogue'), body)
        with self.assertRaises(ListIncomplete):
            v.claim('i000')
        # a manifest that disagrees with the items
        w2, f2, _ = make(3)
        f2.rows[(PK, 'manifest/list')]['b'] = {'B': json.dumps(
            {'v': 1, 'n': 3, 'sha256': '0' * 64}).encode()}
        with self.assertRaises(ListIncomplete):
            other(w2, 'n2/w1').status()
        f2.rows[(PK, 'manifest/list')]['b'] = {'B': json.dumps(
            {'v': 1, 'n': 4, 'sha256': wl.digest_of(w2.items())}).encode()}
        with self.assertRaises(ListIncomplete):
            other(w2, 'n3/w1').claim_next()

    def test_a_second_add_items_with_other_items_is_refused(self):
        w, f, _ = make()
        items = {'a': {'v': 1}, 'b': {'v': 2}}
        w.add_items(items)
        n = len(f.puts)
        for bad in ({**items, 'c': {'v': 3}},                    # extra
                    {'a': {'v': 1}},                              # missing
                    {'a': {'v': 1}, 'b': {'v': 99}}):             # changed
            with self.assertRaises(ListComplete):
                w.add_items(bad)
            with self.assertRaises(ItemConflict):                # it is also an ItemConflict
                other(w, 'n2/w1').add_items(bad)
        self.assertEqual(len(f.puts), n)
        self.assertEqual(w.add_items(items), {'written': 0, 'same': 2})   # the same list: fine
        self.assertEqual(w.add_items(list(items.items())[::-1]), {'written': 0, 'same': 2})

    def test_items_in_the_table_that_the_call_does_not_list_are_refused(self):
        w, f, _ = make()
        f.put_script = [None, 'denied']
        with self.assertRaises(DynamoPermanent):
            w.add_items({'a': {}, 'b': {}})                      # 'a' written, then died
        with self.assertRaises(ItemConflict):
            w.add_items({'b': {}, 'c': {}})                      # a different list
        self.assertNotIn((PK, 'manifest/list'), f.rows)

    def test_rerun_after_a_crash_with_a_changed_payload_is_refused(self):
        w, f, _ = make()
        f.put_script = [None, None, 'denied']
        with self.assertRaises(DynamoPermanent):
            w.add_items({'a': {'v': 1}, 'b': {'v': 2}, 'c': {'v': 3}})
        n = len(f.puts)
        with self.assertRaises(ItemConflict):
            w.add_items({'a': {'v': 1}, 'b': {'v': 99}, 'c': {'v': 3}})
        self.assertEqual(len(f.puts), n)                         # refused before writing anything
        self.assertNotIn((PK, 'manifest/list'), f.rows)

    def test_crash_after_every_item_and_before_the_manifest_is_healed(self):
        w, f, _ = make()
        items = {f'i{k}': {'k': k} for k in range(4)}
        f.put_script = [None] * 4 + ['denied']                   # all items land, the manifest does not
        with self.assertRaises(DynamoPermanent):
            w.add_items(items)
        self.assertEqual(len([k for k in f.rows if k[1].startswith('item/')]), 4)
        self.assertNotIn((PK, 'manifest/list'), f.rows)
        v = other(w, 'n2/w1')
        with self.assertRaises(ListIncomplete):
            v.claim_next()
        # nothing new to write, yet the manifest must follow
        self.assertEqual(v.add_items(items), {'written': 0, 'same': 4})
        self.assertIn((PK, 'manifest/list'), f.rows)
        self.assertEqual(v.counters['manifests_written'], 1)
        self.assertIsNotNone(other(w, 'n3/w1').claim_next())

    def test_empty_list_is_refused(self):
        w, f, _ = make()
        with self.assertRaises(ValueError):
            w.add_items({})
        self.assertEqual(f.puts, [])

    def test_two_workers_adding_at_once_agree(self):
        w, f, _ = make()
        items = {f'i{k}': {'k': k} for k in range(10)}
        ws = [other(w, f'n{k}/w1') for k in range(4)]
        bar, errs = threading.Barrier(4), []

        def run(x):
            bar.wait()
            try:
                x.add_items(items)
            except Exception as e:                               # noqa: BLE001
                errs.append(e)
        ts = [threading.Thread(target=run, args=(x,)) for x in ws]
        [t.start() for t in ts]
        [t.join() for t in ts]
        self.assertEqual(errs, [])
        self.assertEqual(len([k for k in f.rows if k[1].startswith('item/')]), 10)
        self.assertEqual(len([k for k in f.puts if k[1] == 'manifest/list']) >= 1, True)
        self.assertEqual(len(w.status()), 10)


class Burst(unittest.TestCase):
    """160 workers start together on 96 items, all holding the same stale
    snapshot (the worst start).  Without the early rescan every loser walked
    its whole candidate list: about 6,500 lost claims (a write unit each) on
    the fake.  With it the figure is a few hundred."""
    LOST_BOUND = 600          # observed 244 to 316 over 30 runs; the old code made 6,200 to 6,900

    def run_burst(self, latency, seed):
        import random
        from unittest import mock
        w0, f, clock = make(96, fake=FakeTable(latency=latency))
        n = 160
        ws = [WorkList(w0.store, w0.list_id, f'n{i // 32}/w{i % 32}', clock=clock,
                       mono=clock.mono, rng=random.Random(seed * 1000 + i),
                       skew_limit_s=None) for i in range(n)]    # not about the clock
        for w in ws:
            w.items()
            w._verify()
        snap = WorkList._states(w0)
        bar = threading.Barrier(n)
        orig = WorkList._states

        def stale_first(self, deep=False):
            if not getattr(self, '_seen', False):
                self._seen = True
                bar.wait()
                return dict(snap)
            return orig(self, deep)
        got = []
        with mock.patch.object(WorkList, '_states', stale_first):
            ts = [threading.Thread(target=lambda x=x: got.append(x.claim_next())) for x in ws]
            [t.start() for t in ts]
            [t.join() for t in ts]
        return got, ws, f

    def test_start_burst_loses_few_claims(self):
        for latency, seed in ((0.0, 1), (0.001, 2), (0.0, 3)):
            got, ws, f = self.run_burst(latency, seed)
            won = [g for g in got if g]
            self.assertEqual(len(won), 96)
            self.assertEqual(len({g.item_id for g in won}), 96)       # every item exactly once
            self.assertEqual(len([g for g in got if g is None]), 64)  # the rest find nothing left
            lost = sum(w.counters['claims_lost'] for w in ws)
            self.assertLess(lost, self.LOST_BOUND, (latency, seed))
            self.assertEqual(sum(w.counters['claims_won'] for w in ws), 96)
            self.assertTrue(all(f.lease(PK, g.item_id)['a'] == '1' for g in won))

    def test_a_worker_rescans_after_three_losses_in_a_row(self):
        w, f, clock = make(10)
        mine = other(w, 'me/w1')
        orig = WorkList._states
        snap = orig(w)                                   # everything open
        first = [True]

        def states(deep=False):
            if first[0]:                                 # the snapshot is stale before it is used
                first[0] = False
                for k in range(9):
                    other(w, f'n{k}/w').claim(f'i{k:03d}')
                return dict(snap)
            return orig(mine, deep)
        mine._states = states
        lease = mine.claim_next()
        self.assertEqual(lease.item_id, 'i009')
        self.assertLessEqual(mine.counters['claims_lost'], 3)    # then it looked again


class Incomplete(unittest.TestCase):
    """A result is only a result if the program says it covered the item."""
    def test_complete_is_required_and_must_be_a_bool(self):
        w, f, _ = make(1)
        lease = w.claim('i000')
        with self.assertRaises(TypeError):
            w.finish(lease, 1)
        for bad in (1, None, 'yes'):
            with self.assertRaises(ValueError):
                w.finish(lease, 1, complete=bad)
        self.assertFalse([k for k in f.rows if k[1].startswith('done/')])

    def test_incomplete_finish_writes_no_result_and_frees_the_item(self):
        w, f, clock = make(1)
        w2 = other(w, 'n2/w1')
        lease = w.claim('i000')
        self.assertEqual(w.finish(lease, {'part': 1}, complete=False), 'incomplete')
        self.assertFalse([k for k in f.rows if k[1].startswith('done/')])
        row = f.lease(PK, 'i000')
        self.assertEqual((row['x'], row['fs']), ('0', ['1']))
        self.assertNotIn('f', row)                                # not sealed
        self.assertEqual(w.status()['i000'].state, 'expired')     # claimable at once
        self.assertEqual(w.status()['i000'].failures, 1)
        again = w2.claim('i000')
        self.assertEqual(again.attempt, 2)                        # the attempt number still counts claims
        self.assertEqual(w2.finish(again, {'part': 2}, complete=False), 'incomplete')
        self.assertEqual(f.lease(PK, 'i000')['fs'], ['1', '2'])  # the failure count is its own
        third = w.claim('i000')
        self.assertEqual(w.finish(third, {'all': 1}, complete=True), 'written')
        self.assertEqual(w.status()['i000'].state, 'done')
        self.assertEqual(w.status()['i000'].failures, 2)
        self.assertEqual(w.counters['finish_incomplete'], 1)
        self.assertEqual(w2.counters['finish_incomplete'], 1)
        rep = w.audit(verify_pointers=True)
        self.assertEqual((len(rep['rows']), rep['gaps']), (1, []))
        self.assertTrue(rep['rows'][0]['complete'])
        self.assertTrue(w.read_result('i000')['complete'])

    def test_a_lost_reply_does_not_count_a_failure_twice(self):
        w, f, _ = make(1)
        lease = w.claim('i000')
        f.update_script = ['lost']                        # the write landed, the reply did not
        self.assertEqual(w.finish(lease, 'x', complete=False), 'incomplete')
        self.assertEqual(len(f.updates), 3)               # the claim, the update, its resend
        self.assertEqual(f.lease(PK, 'i000')['fs'], ['1'])
        self.assertEqual(w.status()['i000'].failures, 1)
        self.assertFalse(lease.lost)
        again = w.claim('i000')
        f.update_script = ['lost', 'lost']
        w.finish(again, 'x', complete=False)
        self.assertEqual(w.status()['i000'].failures, 2)  # one more attempt, one more failure

    def test_releasing_without_failure_does_not_count_one(self):
        w, f, _ = make(1)
        lease = w.claim('i000')
        w.release(lease)
        self.assertNotIn('fs', f.lease(PK, 'i000'))
        self.assertEqual(w.status()['i000'].failures, 0)

    def test_a_stale_incomplete_finish_does_not_disturb_the_new_owner(self):
        w, f, clock = make(1)
        w2 = other(w, 'n2/w1')
        stale = w.claim('i000')
        clock.t += 2000
        fresh = w2.claim('i000')
        self.assertEqual(w.finish(stale, 'x', complete=False), 'incomplete')
        row = f.lease(PK, 'i000')
        self.assertEqual((row['o'], row['a'], row['x']), ('n2/w1', '2', str(fresh.expires_ms)))
        self.assertNotIn('fs', row)
        self.assertTrue(w2.renew(fresh))

    def test_audit_counts_missing_and_not_complete_results_as_gaps(self):
        w, f, _ = make(3)
        a = w.claim('i000')
        w.finish(a, 1, complete=True)
        # someone else's code wrote a record with no `complete` field, and one with false
        for item, extra in (('i001', {}), ('i002', {'complete': False})):
            rec = {'v': 1, 'item': item, 'owner': 'x', 'attempt': 1, **extra}
            w.store.put_if_absent(w._name('done', item), json.dumps(rec).encode())
        rep = w.audit(verify_pointers=True)
        self.assertEqual(rep['gaps'], ['i001', 'i002'])
        self.assertEqual({r['item']: r['complete'] for r in rep['rows']},
                         {'i000': True, 'i001': False, 'i002': False})


class SdkRetry(unittest.TestCase):
    """botocore resends a call whose reply was lost.  If the first send landed
    the resend fails its condition against our own write."""
    def test_claim_that_landed_is_recognised_by_its_nonce(self):
        w, f, _ = make(1)
        f.update_script = ['lost_sdk']
        lease = w.claim('i000')
        self.assertIsNotNone(lease)
        self.assertEqual((lease.attempt, w.counters['claims_won'], w.counters['claims_lost']),
                         (1, 1, 0))
        self.assertEqual(len(f.updates), 1)
        self.assertEqual(f.lease(PK, 'i000')['n'], lease.nonce)
        self.assertTrue(w.renew(lease))

    def test_a_real_condition_failure_after_a_retry_is_still_held(self):
        w, f, _ = make(1)
        w2 = other(w, 'n2/w1')
        w2.claim('i000')
        f.ccf_retries = 2
        self.assertEqual(w.try_claim('i000'), (None, 'held'))
        self.assertEqual(w.counters['claims_lost'], 1)

    def test_same_owner_name_but_another_nonce_is_not_ours(self):
        """Read-back compares the nonce, not only the owner name."""
        w, f, _ = make(1)
        first = w.claim('i000')
        f.ccf_retries = 1
        self.assertEqual(w.try_claim('i000'), (None, 'held'))     # SDK-retry path
        f.ccf_retries = 0
        f.update_script = ['timeout']
        self.assertEqual(w.try_claim('i000'), (None, 'held'))     # timeout read-back path
        self.assertEqual(f.lease(PK, 'i000')['n'], first.nonce)
        self.assertEqual(f.lease(PK, 'i000')['a'], '1')

    def test_finish_that_landed_before_a_resend_is_written_not_exists(self):
        w, f, _ = make(1)
        lease = w.claim('i000')
        f.put_script = ['lost_sdk']
        self.assertEqual(w.finish(lease, {'v': 1}, complete=True), 'written')
        self.assertEqual((w.counters['finish_written'], w.counters['finish_exists']), (1, 0))
        self.assertEqual(w.read_result('i000')['result'], {'v': 1})

    def test_add_items_that_landed_before_a_resend(self):
        w, f, _ = make()
        f.put_script = ['lost_sdk']
        self.assertEqual(w.add_items({'a': {'v': 1}}), {'written': 1, 'same': 0})


class MonotonicTimers(unittest.TestCase):
    def test_a_step_back_of_the_wall_clock_changes_no_decision_of_the_owner(self):
        w, f, clock = make(1)
        lease = w.claim('i000')
        clock.jump_wall(-300_000)                         # NTP steps back
        self.assertFalse(w.due(lease))
        self.assertTrue(w.trusted(lease))
        clock.t += 301                                    # real time passes
        self.assertTrue(w.due(lease))
        self.assertTrue(w.trusted(lease))
        clock.t += 300
        self.assertFalse(w.trusted(lease))

    def test_wall_clock_says_too_old_while_monotonic_says_fine(self):
        """A suspended virtual machine: the monotonic clock stood still, the
        wall clock did not.  The owner must not go on trusting the lease."""
        w, f, clock = make(1)
        lease = w.claim('i000')
        clock.jump_wall(100)                              # wall: 100 s, monotonic: 0 s
        self.assertTrue(w.trusted(lease))
        self.assertFalse(w.due(lease))
        clock.jump_wall(1000)                             # wall: 1,100 s, monotonic: 0 s
        self.assertEqual(clock.mono(), 1_000_000.0)       # monotonic really did not move
        self.assertFalse(w.trusted(lease))
        self.assertTrue(w.due(lease))
        self.assertTrue(w.renew(lease))                   # a confirmed renewal restores trust
        self.assertTrue(w.trusted(lease))

    def test_a_step_back_cannot_extend_trust(self):
        w, f, clock = make(1)
        lease = w.claim('i000')
        clock.t += 650                                    # over two thirds of the lease
        self.assertFalse(w.trusted(lease))
        clock.jump_wall(-5000)                            # the wall clock is set back
        self.assertFalse(w.trusted(lease))

    def test_renew_resets_the_monotonic_timer_only_when_confirmed(self):
        w, f, clock = make(1)
        lease = w.claim('i000')
        clock.t += 300
        f.update_script = ['denied']
        with self.assertRaises(DynamoPermanent):
            w.renew(lease)
        self.assertTrue(w.due(lease))                     # not confirmed, still due
        self.assertTrue(w.renew(lease))
        self.assertFalse(w.due(lease))

    def test_expiry_in_the_table_is_still_wall_time(self):
        w, f, clock = make(1)
        lease = w.claim('i000')
        self.assertEqual(f.lease(PK, 'i000')['x'], str(int(clock.t * 1000) + 900_000))
        self.assertEqual(lease.expires_ms, int(clock.t * 1000) + 900_000)


class SealErrors(unittest.TestCase):
    def test_a_permanent_error_on_the_seal_is_raised_and_not_counted(self):
        w, f, _ = make(1)
        lease = w.claim('i000')
        f.update_script = ['denied']
        with self.assertRaises(DynamoPermanent):
            w.finish(lease, 1, complete=True)
        self.assertEqual((w.counters['seals'], w.counters['seal_failed']), (0, 0))
        self.assertIn((PK, 'done/i000'), f.rows)              # the result itself was written
        self.assertNotIn('f', f.lease(PK, 'i000'))

    def test_a_seal_that_hits_no_lease_is_not_counted(self):
        w, f, clock = make(1)
        ghost = wl.Lease(LIST, 'i000', 'n1/w1', 1, 'n', 0, 0, 0.0)    # never claimed
        self.assertEqual(w.finish(ghost, 1, complete=True), 'written')
        self.assertEqual(w.counters['seals'], 0)

    def test_a_transient_seal_failure_is_still_counted_as_failed(self):
        w, f, _ = make(1)
        lease = w.claim('i000')
        f.update_script = ['timeout'] * 5
        w.finish(lease, 1, complete=True)
        self.assertEqual((w.counters['seals'], w.counters['seal_failed']), (0, 1))


class CostMore(unittest.TestCase):
    def test_a_losing_duplicate_finish_costs_about_the_winners_size(self):
        w, f, clock = make(1)
        w2 = other(w, 'n2/w1')
        a = w.claim('i000')
        clock.t += 1000
        b = w2.claim('i000')
        w.finish(a, {'pad': 'x' * 20_000}, complete=True)
        before = f.wu
        self.assertEqual(w2.finish(b, {'pad': 'y' * 20_000}, complete=True), 'exists')
        units = f.wu - before
        self.assertGreaterEqual(units, 20)                    # the failed put is charged at the stored size
        self.assertLessEqual(units, 22)                       # plus about one seal

    def test_a_lease_record_with_a_namespace_is_one_write_unit(self):
        w, f, _ = make(1, ns='test-runs/run-0001')
        w.claim('i000')
        row = f.rows[(f'test-runs/run-0001/{PK}', 'lease/i000')]
        self.assertLess(size_of(row), 200)
        self.assertEqual(f.wu_by['lease'], 1)


class SkewGuard(unittest.TestCase):
    """The node's clock against DynamoDB's `Date` header."""
    def setUp(self):
        self.w, self.f, self.clock = make(3)

    def attach(self, theta=0.0, rtt=0.0):
        self.f.attach_clock(self.clock, theta, rtt)
        return self.w.check_clock()

    def test_parse_http_date(self):
        import calendar
        want = calendar.timegm((2026, 12, 25, 13, 47, 1))
        self.assertEqual(wl.parse_http_date('Fri, 25 Dec 2026 13:47:01 GMT'), want)
        self.assertEqual(wl.parse_http_date('Fri, 25 Dec 2026 15:47:01 +0200'), want)
        self.assertEqual(wl.parse_http_date('Fri, 25 Dec 2026 13:47:01 -0000'), want)
        for bad in ('', 'yesterday', None, 12345, 'Fri, 99 Dec 2026 13:47:01 GMT'):
            with self.assertRaises(ValueError, msg=repr(bad)):
                wl.parse_http_date(bad)

    def test_a_node_inside_the_limit_is_left_alone(self):
        for theta in (0.0, 10.0, -10.0, 29.0, -29.0):
            w, f, clock = make(2)
            f.attach_clock(clock, theta)
            st = w.check_clock()
            self.assertEqual(st['status'], 'ok', theta)
            self.assertLessEqual(abs(st['estimate_s'] - theta), st['bound_s'] + 1e-9)  # truth inside
            self.assertIsNotNone(w.claim_next())
            self.assertEqual((w.counters['skew_refusals'], w.counters['skew_unknown']), (0, 0))

    def test_refusal_beyond_the_limit_in_both_directions(self):
        for theta in (45.0, -45.0, 3600.0, -3600.0):
            w, f, clock = make(2)
            f.attach_clock(clock, theta)
            self.assertEqual(w.check_clock()['status'], 'skewed', theta)
            updates = len(f.updates)
            calls = [lambda: w.claim('i000'), lambda: w.try_claim('i000'), w.claim_next,
                     lambda: list(w.iter_claim())]
            for call in calls:
                with self.assertRaises(wl.ClockSkew):
                    call()
            self.assertEqual(len(f.updates), updates)                 # nothing was written
            self.assertIsNone(f.lease(PK, 'i000'))
            self.assertEqual(w.counters['skew_refusals'], 4)
            self.assertEqual(w.counters['claims_won'], 0)

    def test_refusal_is_an_error_not_an_empty_answer(self):
        self.attach(60.0)
        with self.assertRaises(wl.ClockSkew) as cm:
            self.w.claim_next()
        self.assertRegex(str(cm.exception), r'\+(59|60)\.\d')       # says which way and how far

    def test_recovery_after_the_clock_is_fixed(self):
        self.assertEqual(self.attach(45.0)['status'], 'skewed')
        with self.assertRaises(wl.ClockSkew):
            self.w.claim_next()
        self.f.theta = 0.0                                            # the node's clock is set right
        st = self.w.check_clock()
        self.assertEqual(st['status'], 'ok')
        self.assertLess(abs(st['estimate_s']), 1.0)
        self.assertIsNotNone(self.w.claim_next())
        self.assertEqual(self.w.counters['skew_refusals'], 1)

    def test_the_error_bound_prevents_a_false_refusal_near_the_limit(self):
        # node 31.4 s ahead: |estimate| is about 31.5, over the limit
        st = self.attach(31.4, rtt=0.0)
        self.assertEqual((st['status'], st['bound_s']), ('skewed', 0.5))
        # the same node, but the call took 4 s: the measurement could be 2.5 s off
        w, f, clock = make(2)
        f.attach_clock(clock, 31.4, rtt=4.0)
        st = w.check_clock()
        self.assertAlmostEqual(st['bound_s'], 2.5)
        self.assertGreater(abs(st['estimate_s']), 30)                  # the estimate alone is over
        self.assertEqual(st['status'], 'ok')                           # the bound says "not sure"
        self.assertIsNotNone(w.claim_next())
        self.assertEqual(w.counters['skew_refusals'], 0)

    def test_the_bound_is_half_the_call_plus_one_second_of_resolution(self):
        for rtt in (0.0, 0.2, 1.0, 3.0):
            w, f, clock = make(1)
            f.attach_clock(clock, 5.0, rtt)
            st = w.check_clock()
            self.assertAlmostEqual(st['bound_s'], (rtt + 1) / 2, msg=rtt)
            self.assertLessEqual(abs(st['estimate_s'] - 5.0), st['bound_s'] + 1e-9)

    def test_samples_at_different_moments_narrow_the_bound(self):
        w, f, clock = make(1)
        f.attach_clock(clock, 10.3)
        a = w.check_clock()
        clock.t += 0.5
        b = w.check_clock()
        self.assertEqual((a['bound_s'], b['used']), (0.5, 2))
        self.assertLess(b['bound_s'], 0.5)
        self.assertLessEqual(abs(b['estimate_s'] - 10.3), b['bound_s'] + 1e-9)

    def test_an_old_offset_is_dropped_when_the_new_sample_disagrees(self):
        self.attach(45.0)
        self.f.theta = 2.0
        st = self.w.check_clock()
        self.assertEqual((st['used'], st['status']), (1, 'ok'))

    def test_no_header_means_unknown_and_behaves_as_before(self):
        w, f, clock = make(2)                                          # the fake sends no Date
        st = w.check_clock()
        self.assertEqual((st['status'], st['samples'], st['estimate_s']), ('unknown', 0, None))
        lease = w.claim_next()
        self.assertIsNotNone(lease)
        self.assertTrue(w.renew(lease))
        self.assertEqual(w.counters['skew_unknown'], 2)                # one claim, one renew
        self.assertEqual(w.counters['skew_refusals'], 0)

    def test_require_clock_fails_closed_at_start_when_the_clock_is_unknown(self):
        w, f, clock = make(2)                                          # the fake sends no Date
        with self.assertRaises(wl.ClockSkew) as cm:
            w.require_clock()
        self.assertIn('no usable Date header', str(cm.exception))
        self.assertEqual(w.counters['skew_refusals'], 1)
        for junk in ('not a date', ''):
            w, f, clock = make(2)
            f.attach_clock(clock, 0.0)
            f.date_override = junk
            with self.assertRaises(wl.ClockSkew):
                w.require_clock()

    def test_require_clock_refuses_a_skewed_node_and_passes_a_good_one(self):
        w, f, clock = make(2)
        f.attach_clock(clock, 100.0)
        with self.assertRaises(wl.ClockSkew) as cm:
            w.require_clock()
        self.assertIn('+99.5', str(cm.exception).replace(' ', ''))
        w, f, clock = make(2)
        f.attach_clock(clock, 3.0)
        st = w.require_clock()
        self.assertEqual(st['status'], 'ok')
        self.assertIsNotNone(w.claim_next())

    def test_require_clock_does_nothing_when_the_guard_is_off(self):
        w, f, clock = make(2, skew_limit_s=None)
        self.assertEqual(w.require_clock()['status'], 'unknown')       # no raise, no extra read

    def test_a_malformed_header_is_ignored_and_counted(self):
        for junk in ('not a date', '', 'Fri, 99 Dec 2026 13:47:01 GMT'):
            w, f, clock = make(2)
            f.attach_clock(clock, 0.0)
            f.date_override = junk
            self.assertEqual(w.check_clock()['status'], 'unknown')
            self.assertGreaterEqual(w.counters['skew_bad_samples'], 1)
            self.assertIsNotNone(w.claim_next())                       # not a reason to stop
        w, f, clock = make(1, )
        f.attach_clock(clock, 0.0)
        w2 = WorkList(w.store, LIST, 'x/w', clock=clock, mono=clock.mono,
                      date_parser=lambda raw: 1 / 0)
        self.assertEqual(w2.check_clock()['status'], 'unknown')
        self.assertGreaterEqual(w2.counters['skew_bad_samples'], 1)

    def test_header_name_is_found_in_any_case(self):
        w, f, clock = make(1)
        f.attach_clock(clock, 0.0)
        orig = f._stamp

        def upper(resp):
            r = orig(resp)
            h = r['ResponseMetadata']['HTTPHeaders']
            h['Date'] = h.pop('date')
            return r
        f._stamp = upper
        self.assertEqual(w.check_clock()['status'], 'ok')

    def test_a_wrong_timezone_in_the_parser_is_seen(self):
        w, f, clock = make(1)
        f.attach_clock(clock, 0.0)
        w2 = WorkList(w.store, LIST, 'x/w', clock=clock, mono=clock.mono,
                      date_parser=lambda raw: wl.parse_http_date(raw) + 3600)   # an hour off
        self.assertEqual(w2.check_clock()['status'], 'skewed')

    def test_renew_is_refused_and_the_owner_is_told_to_stop(self):
        lease = self.w.claim('i000')
        self.assertIsNotNone(lease)
        self.f.attach_clock(self.clock, 60.0)                          # the clock goes bad
        self.w.status()                                                # any call gives a sample
        before = (len(self.f.updates), self.f.lease(PK, 'i000')['x'])
        self.assertFalse(self.w.trusted(lease))
        self.assertFalse(self.w.renew(lease))
        self.assertTrue(lease.skewed)
        self.assertFalse(lease.lost)                                   # still ours in the table
        self.assertEqual((len(self.f.updates), self.f.lease(PK, 'i000')['x']), before)
        self.assertEqual(self.w.counters['skew_refusals'], 1)
        self.assertEqual(self.w.counters['renewals'], 0)
        self.assertTrue(self.w.release(lease))                         # giving it back is allowed
        self.assertEqual(self.f.lease(PK, 'i000')['x'], '0')

    def test_trust_follows_the_clock_state(self):
        lease = self.w.claim('i000')
        self.attach(0.0)
        self.assertTrue(self.w.trusted(lease))
        self.f.theta = 90.0
        self.w.check_clock()
        self.assertFalse(self.w.trusted(lease))                        # no renew call needed

    def test_finish_still_works_and_records_the_estimate(self):
        lease = self.w.claim('i000')
        self.attach(45.0)
        self.assertEqual(self.w.finish(lease, {'v': 1}, complete=True), 'written')
        rec = self.w.read_result('i000')
        self.assertLessEqual(abs(rec['skew']['estimate_s'] - 45.0), rec['skew']['bound_s'] + 1e-9)
        self.assertEqual(rec['skew']['samples'] >= 1, True)
        self.assertEqual(self.w.audit(verify_pointers=True)['rows'][0]['skew'], rec['skew'])
        self.assertEqual(self.w.counters['skew_refusals'], 0)         # finishing is never refused

    def test_finish_records_none_when_the_clock_is_unknown(self):
        lease = self.w.claim('i000')
        self.w.finish(lease, 1, complete=True)
        self.assertIsNone(self.w.read_result('i000')['skew'])

    def test_samples_are_kept_in_a_bounded_window(self):
        self.attach(0.0)
        for _ in range(100):
            self.w.status()
        self.assertEqual(len(self.w._samples), wl.SKEW_WINDOW)
        self.assertEqual(self.w.skew_state()['samples'], wl.SKEW_WINDOW)

    def test_old_samples_expire(self):
        self.attach(0.0)
        self.assertEqual(self.w.skew_state()['status'], 'ok')
        self.clock.t += 299
        self.assertEqual(self.w.skew_state()['status'], 'ok')       # five minutes: still used
        self.clock.t += 2
        st = self.w.skew_state()
        self.assertEqual(st['status'], 'unknown')
        self.assertEqual(st['age_s'], 301)

    def test_every_kind_of_call_gives_a_sample(self):
        self.attach(0.0)
        for call in (lambda: self.w.claim('i000'), self.w.status,
                     lambda: self.w.add_items({f'i{k:03d}': {'k': k} for k in range(3)}),
                     lambda: self.w.read_result('i000'), lambda: self.w.release(self.w.claim('i001'))):
            self.w._samples.clear()
            call()
            self.assertGreaterEqual(len(self.w._samples), 1)

    def test_switched_off_with_none(self):
        w, f, clock = make(2, skew_limit_s=None)
        f.attach_clock(clock, 3600.0)
        self.assertIsNotNone(w.claim_next())
        self.assertEqual(w.counters['skew_unknown'], 0)
        self.assertEqual(len(w._samples), 0)

    def test_counters_are_exact(self):
        w, f, clock = make(3)
        lease = w.claim('i000')                                        # unknown 1
        self.assertTrue(w.renew(lease))                                # unknown 2
        f.attach_clock(clock, 0.0)
        w.check_clock()
        self.assertIsNotNone(w.claim('i001'))                          # ok
        f.theta = 99.0
        w.check_clock()
        for call in (w.claim_next, lambda: w.claim('i002')):
            with self.assertRaises(wl.ClockSkew):
                call()                                                 # 2 refusals
        self.assertFalse(w.renew(lease))                               # 1 refusal
        self.assertEqual(w.finish(lease, 1, complete=True), 'written') # not counted
        c = w.counters
        self.assertEqual((c['skew_unknown'], c['skew_refusals'], c['skew_bad_samples']), (2, 3, 0))

    def test_two_worklists_on_one_store_each_get_samples(self):
        a = self.w
        b = other(a, 'n2/w1')
        self.f.attach_clock(self.clock, 0.0)
        a.items(refresh=True)
        self.assertGreaterEqual(len(a._samples), 1)
        self.assertGreaterEqual(len(b._samples), 1)                    # same store, same tap
        self.assertIs(a.store.ddb, b.store.ddb)

    def test_the_tap_changes_nothing_else(self):
        self.attach(0.0)
        with self.assertRaises(DynamoPermanent):
            self.f.update_script = ['denied']
            self.w.claim('i000')
        self.assertEqual(self.w.counters['claims_won'], 0)
        lease = self.w.claim('i000')
        self.assertEqual(lease.attempt, 1)

    def test_calls_that_return_no_response_are_not_samples(self):
        self.attach(0.0)
        self.f.can_paginate = lambda op: True
        self.f.get_paginator = lambda op: object()
        before = (self.w.counters['skew_bad_samples'], len(self.w._samples))
        self.assertTrue(self.w.store.ddb.can_paginate('query'))
        self.assertIsNotNone(self.w.store.ddb.get_paginator('query'))
        self.assertEqual((self.w.counters['skew_bad_samples'], len(self.w._samples)), before)


class StaleSamples(unittest.TestCase):
    """A node that made no call for longer than SKEW_SAMPLE_TTL_S has no fresh
    sample.  That must not pass it: it asks again first (reviewer's finding)."""
    def setUp(self):
        self.w, self.f, self.clock = make(3)        # self.w = B, on true time
        self.ca = Clock(self.clock.t + 3600)         # node A: an hour fast
        self.f.attach_clock(self.ca, 3600.0)         # replies carry the true server time
        self.a = WorkList(self.w.store, LIST, 'n2/w1', clock=self.ca, mono=self.ca.mono)
        self.held = [self.w.claim_next() for _ in range(3)]

    def tick(self, dt):
        self.clock.t += dt
        self.ca.t += dt

    def lease_rows(self):
        return {i: dict(self.f.lease(PK, i)) for i in ('i000', 'i001', 'i002')}

    def test_a_skewed_node_is_refused_again_after_an_idle_wait(self):
        self.assertEqual(self.a.check_clock()['status'], 'skewed')
        with self.assertRaises(wl.ClockSkew):
            self.a.claim_next()
        for call in (self.a.claim_next, lambda: self.a.claim('i000'),
                     lambda: self.a.try_claim('i001'), lambda: list(self.a.iter_claim())):
            self.tick(301)                                # the node's samples all expire
            self.assertEqual(self.a.skew_state()['status'], 'unknown')
            rows, updates = self.lease_rows(), len(self.f.updates)
            with self.assertRaises(wl.ClockSkew):
                call()
            self.assertEqual((self.lease_rows(), len(self.f.updates)), (rows, updates))
        self.assertEqual(self.a.counters['skew_stale'], 4)
        self.assertEqual(self.a.counters['claims_won'], 0)

    def test_the_live_lease_is_not_taken_after_the_wait(self):
        self.assertEqual(self.a.check_clock()['status'], 'skewed')
        with self.assertRaises(wl.ClockSkew):
            self.a.claim_next()
        self.tick(301)
        before, updates = self.lease_rows(), len(self.f.updates)
        with self.assertRaises(wl.ClockSkew):
            self.a.claim_next()
        self.assertEqual(self.lease_rows(), before)                 # still attempt 1, B's
        self.assertEqual(before['i000']['a'], '1')
        self.assertEqual(len(self.f.updates), updates)
        self.assertEqual(self.a.counters['skew_refusals'], 2)

    def test_renew_after_an_idle_wait_asks_again_and_refuses(self):
        w, f, clock = make(2)
        f.attach_clock(clock, 0.0)                          # the clock is fine ...
        lease = w.claim('i000')
        self.assertTrue(w.trusted(lease))
        f.theta = 3600.0                                    # ... then it is not (a step)
        clock.t += 301
        updates = len(f.updates)
        self.assertFalse(w.renew(lease))
        self.assertTrue(lease.skewed)
        self.assertFalse(lease.lost)
        self.assertEqual(len(f.updates), updates)
        self.assertEqual((w.counters['skew_stale'], w.counters['skew_refusals']), (1, 1))

    def test_trusted_after_an_idle_wait_asks_again(self):
        w, f, clock = make(2)
        f.attach_clock(clock, 0.0)
        lease = w.claim('i000')
        f.theta = 3600.0
        clock.t += 301                                      # lease age 301 s: timers still say yes
        self.assertLess(w._age_ms(lease), w.lease_ms * 2 / 3)
        self.assertFalse(w.trusted(lease))
        self.assertEqual(w.counters['skew_stale'], 1)

    def test_trusted_does_not_raise_when_the_refresh_cannot_be_answered(self):
        w, f, clock = make(2)
        f.attach_clock(clock, 0.0)
        lease = w.claim('i000')
        clock.t += 301
        orig = f.get_item
        f.get_item = lambda **kw: (_ for _ in ()).throw(FakeClientError('InternalServerError', 500))
        try:
            self.assertTrue(w.trusted(lease))               # timers only, as renew would also fail
        finally:
            f.get_item = orig

    def test_a_verdict_that_arrives_with_the_scan_stops_the_claim(self):
        w, f, clock = make(3)
        f.attach_clock(clock, 0.0)
        w._verify()                                         # manifest read and kept
        self.assertEqual(w.check_clock()['status'], 'ok')   # a fresh, good sample
        f.theta = 3600.0                                    # the clock steps; nobody has looked yet
        updates = len(f.updates)
        with self.assertRaises(wl.ClockSkew):
            w.claim_next()                                  # the start guard still sees "ok"
        self.assertEqual(len(f.updates), updates)           # ... the scan's sample stopped it
        self.assertEqual(w.counters['claims_won'], 0)
        self.assertEqual(w.counters['skew_refusals'], 1)

    def test_no_header_after_the_wait_is_counted_apart_and_not_repeated_at_once(self):
        w, f, clock = make(3)
        f.attach_clock(clock, 0.0)
        w.check_clock()
        f.node_clock = None                                 # replies stop carrying a Date header
        clock.t += 301
        self.assertIsNotNone(w.claim_next())
        self.assertEqual((w.counters['skew_stale'], w.counters['skew_unknown']), (1, 1))
        self.assertIsNotNone(w.claim_next())                # within 5 s: no second refresh
        self.assertEqual((w.counters['skew_stale'], w.counters['skew_unknown']), (1, 2))
        clock.t += 6
        self.assertIsNotNone(w.claim_next())
        self.assertEqual((w.counters['skew_stale'], w.counters['skew_unknown']), (2, 3))

    def test_a_node_that_never_had_a_header_makes_no_extra_calls(self):
        w, f, clock = make(3)                               # no Date header at all
        w.claim_next()
        gets = len([1 for _ in f.updates])
        clock.t += 301
        w.claim_next()
        self.assertEqual(w.counters['skew_stale'], 0)
        self.assertEqual(w.counters['skew_unknown'], 2)
        self.assertEqual(len(f.updates), gets + 1)


class SecondReview(unittest.TestCase):
    """The independent review of 2026-12-25: holes that let a node with a bad clock
    claim, a claim that landed late, and a repeated finish."""

    def test_a_failed_refresh_does_not_let_the_next_claim_through(self):
        w, f, clock = make(3)                                   # B, true time
        ca = Clock(clock.t + 3600)                              # A: an hour fast
        f.attach_clock(ca, 3600.0)
        a = WorkList(w.store, LIST, 'n2/w1', clock=ca, mono=ca.mono)
        self.assertEqual(a.check_clock()['status'], 'skewed')
        a._verify()                                             # the manifest is read once and kept
        clock.t += 301
        ca.t += 301                                             # every sample is too old
        f.get_fail_all = True                                   # the refresh read gets no answer
        with self.assertRaises(S3Transient):
            a.try_claim('i000')
        f.get_fail_all = False
        clock.t += 1
        ca.t += 1                                               # a second later: inside the 5 s rate limit
        updates = len(f.updates)
        with self.assertRaises(wl.ClockSkew):                   # the retry must ask again, not be waved through
            a.try_claim('i000')
        self.assertEqual(len(f.updates), updates)
        self.assertEqual(a.counters['claims_won'], 0)
        lease = w.claim('i000')                                 # and B's own claim is untouched by all this
        self.assertEqual(lease.attempt, 1)

    def test_a_step_of_the_wall_clock_drops_the_old_samples(self):
        w, f, clock = make(2)
        f.attach_clock(clock, 0.0)
        self.assertEqual(w.check_clock()['status'], 'ok')
        clock.jump_wall(3600)                                   # NTP steps the clock an hour; monotonic does not move
        f.theta = 3600.0                                        # the server did not move
        self.assertEqual(w.skew_state()['status'], 'unknown')   # the old sample says nothing now
        updates = len(f.updates)
        with self.assertRaises(wl.ClockSkew):                   # try_claim asks again and refuses
            w.try_claim('i000')
        self.assertEqual(len(f.updates), updates)
        self.assertEqual(w.counters['skew_stale'], 1)

    def test_a_small_step_leaves_the_samples_alone(self):
        w, f, clock = make(2)
        f.attach_clock(clock, 0.0)
        w.check_clock()
        clock.jump_wall(1.0)                                    # inside SKEW_STEP_TOL_S
        self.assertEqual(w.skew_state()['status'], 'ok')

    def test_a_claim_whose_first_send_lands_late_is_still_ours(self):
        w, f, clock = make(1)
        f.update_script = ['timeout']                           # the first send gets no answer
        seen = {}
        orig = f.update_item

        def spy(*a, **kw):
            seen['kw'] = kw
            return orig(*a, **kw)
        f.update_item = spy
        orig_row = w._get_lease_row
        landed = []

        def late(item_id):
            r = orig_row(item_id)                               # the read-back finds nothing ...
            if not landed:
                landed.append(1)
                orig(**seen['kw'])                              # ... and then the first send lands
            return r
        w._get_lease_row = late
        lease, why = w.try_claim('i000')
        self.assertIsNotNone(lease, why)                        # not "held" by ourselves
        self.assertEqual((lease.attempt, why), (1, 'won'))
        self.assertEqual(w.counters['claims_won'], 1)

    def test_a_second_thread_does_not_pass_while_the_first_ones_refresh_is_in_flight(self):
        w, f, clock = make(3)
        ca = Clock(clock.t + 3600)                              # A: an hour fast
        f.attach_clock(ca, 3600.0)
        a = WorkList(w.store, LIST, 'n2/w1', clock=ca, mono=ca.mono)
        self.assertEqual(a.check_clock()['status'], 'skewed')
        a._verify()
        clock.t += 301
        ca.t += 301                                             # every sample is too old
        entered, gate = threading.Event(), threading.Event()
        orig = f.get_item
        first = []

        def slow_get(*args, **kw):
            if not first:
                first.append(1)
                entered.set()
                gate.wait(10)                                   # the refresh read is in flight
            return orig(*args, **kw)
        f.get_item = slow_get
        out = {}

        def run(name, item):
            try:
                out[name] = a.try_claim(item)
            except Exception as exc:                            # noqa: BLE001
                out[name] = exc
        t1 = threading.Thread(target=run, args=('t1', 'i000'))
        t1.start()
        self.assertTrue(entered.wait(5))
        t2 = threading.Thread(target=run, args=('t2', 'i001'))
        t2.start()
        time.sleep(0.3)                                         # t2 reaches the guard while t1's read is in flight
        gate.set()
        t1.join(10)
        t2.join(10)
        self.assertIsInstance(out['t1'], wl.ClockSkew)
        self.assertIsInstance(out['t2'], wl.ClockSkew)          # not waved through as 'unknown'
        self.assertEqual(a.counters['claims_won'], 0)

    def _stale_fast_node(self):
        w, f, clock = make(3)
        ca = Clock(clock.t + 3600)                              # A: an hour fast
        f.attach_clock(ca, 3600.0)
        a = WorkList(w.store, LIST, 'n2/w1', clock=ca, mono=ca.mono)
        a.check_clock()
        a._verify()
        clock.t += 301
        ca.t += 301                                             # every sample is too old
        return a, f, clock, ca

    def _block_first_read(self, f, after=None):
        entered, gate, first = threading.Event(), threading.Event(), []
        orig = f.get_item

        def slow_get(*args, **kw):
            if not first:
                first.append(1)
                entered.set()
                gate.wait(10)
                if after is None:
                    f.get_fail_all = True                       # and then the table does not answer
                else:
                    after()
            return orig(*args, **kw)
        f.get_item = slow_get
        return entered, gate

    def test_during_an_outage_waiting_threads_do_not_each_repeat_the_failing_read(self):
        a, f, clock, ca = self._stale_fast_node()
        entered, gate = self._block_first_read(f)
        out = {}

        def run(name):
            try:
                out[name] = a.try_claim('i000')
            except Exception as exc:                            # noqa: BLE001
                out[name] = exc
        ts = [threading.Thread(target=run, args=(f't{k}',)) for k in range(4)]
        before = len(f.gets)
        ts[0].start()
        self.assertTrue(entered.wait(5))
        for t in ts[1:]:
            t.start()
        time.sleep(0.3)                                         # the others wait for the first read
        gate.set()
        for t in ts:
            t.join(15)
        reads = len(f.gets) - before
        self.assertTrue(all(isinstance(v, S3Transient) for v in out.values()), out)
        self.assertLessEqual(reads, a.store.retries)            # one failed refresh, not four after one another

    def test_trusted_does_not_wait_behind_a_slow_refresh(self):
        a, f, clock, ca = self._stale_fast_node()
        entered, gate = self._block_first_read(f)
        t = threading.Thread(target=self._swallow, args=(a.try_claim, 'i000'))
        t.start()
        self.assertTrue(entered.wait(5))
        lease = wl.Lease(LIST, 'i001', 'n2/w1', 1, 'n', 0, a.now_ms(), a.mono())
        t0 = time.monotonic()
        a.trusted(lease)
        self.assertLess(time.monotonic() - t0, 1.0)             # not held up for the other thread's read
        gate.set()
        t.join(15)

    @staticmethod
    def _swallow(fn, *args):
        try:
            fn(*args)
        except Exception:                                       # noqa: BLE001
            pass

    def test_a_step_inside_the_refresh_read_does_not_arm_the_rate_limit(self):
        w, f, clock = make(2)
        f.attach_clock(clock, 0.0)
        w.check_clock()
        w._verify()
        clock.t += 301                                          # stale: the next guarded call refreshes
        orig = f.get_item
        first = []

        def stepping(*args, **kw):
            if not first:
                first.append(1)
                clock.jump_wall(3600)                           # the step lands inside the refresh read
                f.theta = 3600.0
            return orig(*args, **kw)
        f.get_item = stepping
        self.assertEqual(w._fresh_state()['status'], 'unknown')           # the spoiled sample is thrown away
        self.assertEqual(w.counters['skew_stale'], 1)
        clock.t += 1
        self.assertEqual(w._fresh_state()['status'], 'skewed')            # the next call asks again, at once
        self.assertEqual(w.counters['skew_stale'], 2)

    def test_a_step_right_after_a_good_refresh_is_seen_at_once(self):
        w, f, clock = make(2)
        f.attach_clock(clock, 0.0)
        self.assertEqual(w.check_clock()['status'], 'ok')
        clock.t += 301                                          # the sample is too old: the next call refreshes
        lease, _ = w.try_claim('i000')
        self.assertIsNotNone(lease)
        self.assertEqual(w.counters['skew_stale'], 1)
        clock.jump_wall(3600)                                   # then the clock is stepped, a second later
        f.theta = 3600.0
        clock.t += 1
        updates = len(f.updates)
        with self.assertRaises(wl.ClockSkew):
            w.try_claim('i001')
        self.assertEqual(len(f.updates), updates)

    def test_a_step_during_a_call_gives_no_sample(self):
        w, f, clock = make(2)
        f.attach_clock(clock, 0.0)
        orig = f.get_item

        def stepping(*args, **kw):
            clock.jump_wall(100)                                # the wall clock is stepped in the middle of the call
            f.theta = 100.0
            return orig(*args, **kw)
        f.get_item = stepping
        st = w.check_clock()
        self.assertEqual((st['status'], st['samples']), ('unknown', 0))
        self.assertGreaterEqual(w.counters['skew_bad_samples'], 1)

    def test_finish_called_again_after_it_landed_is_still_written(self):
        w, f, clock = make(1)
        lease = w.claim('i000')
        self.assertEqual(w.finish(lease, {'x': 1}, complete=True), 'written')
        clock.t += 5                                            # a new finish time, so the bytes differ
        self.assertEqual(w.finish(lease, {'x': 1}, complete=True), 'written')
        self.assertEqual(w.counters['finish_resent'], 1)
        self.assertEqual(w.finish(lease, {'x': 2}, complete=True), 'exists')   # a different result is not ours
        w2 = other(w, 'n2/w9')
        self.assertEqual(w2.finish(wl.Lease(LIST, 'i000', 'n2/w9', 1, 'n', 0, 0, 0.0), {'x': 1}, complete=True),
                         'exists')                              # nor another worker's
        again = wl.Lease(LIST, 'i000', w.owner, 2, 'n', 0, 0, 0.0)           # nor a later attempt of the same worker
        self.assertEqual(w.finish(again, {'x': 1}, complete=True), 'exists')


    def test_retryable_tells_access_denied_from_an_outage(self):
        self.assertTrue(wl.retryable(S3Transient('throttled')))
        self.assertFalse(wl.retryable(DynamoPermanent('access denied')))
        self.assertFalse(wl.retryable(ValueError('x')))
        self.assertIsInstance(DynamoPermanent('x'), S3Transient)   # why a plain `except S3Transient` is a trap

    def test_threads_that_waited_for_a_refresh_denied_access_get_the_permanent_error(self):
        a, f, clock, ca = self._stale_fast_node()
        entered, gate = self._block_first_read(f, after=lambda: setattr(f, 'get_script', ['denied'] * 50))
        out = {}

        def run(name):
            try:
                out[name] = a.try_claim('i000')
            except Exception as exc:                            # noqa: BLE001
                out[name] = exc
        ts = [threading.Thread(target=run, args=(f't{k}',)) for k in range(3)]
        ts[0].start()
        self.assertTrue(entered.wait(5))
        for t in ts[1:]:
            t.start()
        time.sleep(0.3)
        gate.set()
        for t in ts:
            t.join(15)
        self.assertTrue(all(isinstance(v, DynamoPermanent) for v in out.values()), out)
        self.assertFalse(any(wl.retryable(v) for v in out.values()))

    def test_a_good_refresh_that_is_still_unknown_clears_the_failed_flag(self):
        a, f, clock, ca = self._stale_fast_node()
        f.get_fail_all = True
        with self.assertRaises(S3Transient):                    # one refresh gets no answer
            a.try_claim('i000')
        f.get_fail_all = False
        f.date_override = 'not a date'                          # the next replies answer, but give no usable sample
        entered, gate = self._block_first_read(f, after=lambda: None)
        out = {}

        def run(name, item):
            try:
                out[name] = a.try_claim(item)
            except Exception as exc:                            # noqa: BLE001
                out[name] = exc
        t1 = threading.Thread(target=run, args=('t1', 'i000'))
        t1.start()
        self.assertTrue(entered.wait(5))
        t2 = threading.Thread(target=run, args=('t2', 'i001'))
        t2.start()
        time.sleep(0.3)
        gate.set()
        t1.join(15)
        t2.join(15)
        for k in ('t1', 't2'):                                  # answered, so not told that "the refresh got no answer"
            self.assertNotIsInstance(out[k], Exception, out)

    def test_a_reply_without_a_date_on_another_thread_does_not_arm_the_rate_limit(self):
        w, f, clock = make(2)
        f.attach_clock(clock, 0.0)
        w.check_clock()
        w._verify()
        clock.t += 301                                          # stale: the next guarded call refreshes
        orig = f.get_item
        first = []

        def stepping(*args, **kw):
            if not first:
                first.append(1)
                clock.jump_wall(3600)                           # the step spoils this refresh's own sample
                f.theta = 3600.0
                t = threading.Thread(target=lambda: w._tap_after(w._tap_before(), None))
                t.start()                                       # a call on another thread ends with no reply at all
                t.join(5)
            return orig(*args, **kw)
        f.get_item = stepping
        self.assertEqual(w._fresh_state()['status'], 'unknown')
        clock.t += 1
        self.assertEqual(w._fresh_state()['status'], 'skewed')  # asked again; the other thread's timeout armed nothing
        self.assertEqual(w.counters['skew_stale'], 2)


def _expire(w, clock):
    clock.t += w.lease_ms / 1000 + w.skew_ms / 1000 + 1


class Splitting(unittest.TestCase):
    """finish(split=...): an item's work handed on as child items (PR 3 of the piece-queue plan)."""

    def test_splitting_is_off_by_default_and_a_split_is_refused_without_writing_anything(self):
        w, f, clock = make(2)
        a = w.claim('i000')
        before = len(f.rows)
        with self.assertRaises(wl.SplitRefused):
            w.finish(a, {'n': 1}, complete=True, split=[('a', {'k': 1})])
        self.assertEqual(len(f.rows), before)
        self.assertEqual(w.counters['splits_written'], 0)

    def test_a_list_with_splitting_off_makes_the_same_calls_as_before_and_none_for_children(self):
        w, f, clock = make(2)
        asked = []
        real = w._query
        w._query = lambda kind: (asked.append(kind), real(kind))[1]
        w.status()
        w.finish(w.claim('i000'), {}, complete=True)
        w.audit(verify_pointers=False)
        self.assertEqual(set(asked), {'lease'})                       # items are cached; nothing asks for children
        row = [r for r in f.rows.values() if r.get('sk', {}).get('S') == 'lease/i000'][0]
        self.assertNotIn('ks', row)                                   # the seal carries no list of children

    def test_a_split_makes_children_that_are_claimed_and_finished_like_any_item(self):
        w, f, clock = make(2, splits=2)
        a = w.claim('i000')
        out = w.finish(a, {'note': 'too big'}, complete=True,
                       split=[('a', {'lo': 0}), {'id': 'b', 'payload': {'lo': 5}}])
        self.assertEqual(out, 'written')
        st = w.status()
        self.assertEqual(sorted(st), ['i000', 'i000.a', 'i000.b', 'i001'])
        self.assertEqual((st['i000'].state, st['i000.a'].state), ('done', 'open'))
        self.assertEqual(w.items()['i000.b'], {'lo': 5})
        self.assertEqual(w.depth_of('i000.a'), 1)
        self.assertEqual(w.split_left('i000.a'), 1)
        self.assertEqual(w.split_left('i001'), 2)
        for iid in ('i001', 'i000.a', 'i000.b'):
            w.finish(w.claim(iid), {'ok': iid}, complete=True)
        self.assertEqual(w.counts()['done'], 4)
        rep = w.audit(verify_pointers=True)
        self.assertEqual(rep['gaps'], [])
        rows = {r['item']: r for r in rep['rows']}
        self.assertEqual(rows['i000']['split'], ['i000.a', 'i000.b'])
        self.assertEqual(rows['i001']['split'], [])
        self.assertEqual(w.counters['splits_written'], 1)
        self.assertEqual(w.counters['children_written'], 2)

    def test_the_list_is_not_settled_while_a_child_is_open(self):
        w, f, clock = make(1, splits=1)
        w.finish(w.claim('i000'), {}, complete=True, split=[('a', {})])
        c = w.counts()
        self.assertEqual((c['done'], c['open']), (1, 1))

    def test_another_node_sees_the_children_without_being_told(self):
        w, f, clock = make(1, splits=1)
        v = other(w, 'n2/w1')
        v.splits = 1
        self.assertEqual(sorted(v.status()), ['i000'])
        w.finish(w.claim('i000'), {}, complete=True, split=[('a', {})])
        self.assertEqual(sorted(v.status()), ['i000', 'i000.a'])

    def test_a_node_lost_between_the_result_and_the_children_leaves_a_split_the_next_claim_completes(self):
        w, f, clock = make(1, splits=1)
        a = w.claim('i000')
        real = w._write_children
        w._write_children = lambda *x: (_ for _ in ()).throw(S3Transient('gone'))
        with self.assertRaises(S3Transient):
            w.finish(a, {}, complete=True, split=[('a', {}), ('b', {})])
        w._write_children = real
        self.assertEqual(w.read_result('i000')['split'][0]['id'], 'i000.a')     # the record is there
        self.assertEqual(sorted(w.status()), ['i000'])                          # the children are not
        self.assertNotEqual(w.status()['i000'].state, 'done')                   # and the item is not sealed
        self.assertEqual(w.audit(verify_pointers=False)['gaps'], ['i000'])      # a split without its children is no answer
        _expire(w, clock)
        v = other(w, 'n2/w1')
        v.splits = 1
        self.assertEqual(v.try_claim('i000'), (None, 'done'))                   # healed, not run again
        self.assertEqual(sorted(v.status()), ['i000', 'i000.a', 'i000.b'])
        self.assertEqual(v.status()['i000'].state, 'done')
        self.assertEqual(v.counters['children_healed'], 2)

    def test_a_result_that_was_there_first_stands_and_a_late_split_makes_no_children(self):
        w, f, clock = make(1, splits=1)
        a = w.claim('i000')
        _expire(w, clock)
        v = other(w, 'n2/w1')
        v.splits = 1
        b = v.claim('i000')
        self.assertEqual(v.finish(b, {'whole': True}, complete=True), 'written')
        out = w.finish(a, {}, complete=True, split=[('a', {})])                 # the stale owner, too late
        self.assertEqual(out, 'exists')
        self.assertEqual(sorted(w.status()), ['i000'])
        self.assertEqual(w.counters['splits_written'], 0)

    def test_a_split_that_was_there_first_stands_and_its_children_are_written_by_whoever_finishes_last(self):
        w, f, clock = make(1, splits=1)
        a = w.claim('i000')
        real = w._write_children
        w._write_children = lambda *x: (_ for _ in ()).throw(S3Transient('gone'))
        with self.assertRaises(S3Transient):
            w.finish(a, {}, complete=True, split=[('a', {'who': 'a'})])
        w._write_children = real
        _expire(w, clock)
        v = other(w, 'n2/w1')
        v.splits = 1
        # B holds a lease on the item (made by hand, so the heal in try_claim cannot run first) and
        # finishes with a split of its own, after A's split record is already there:
        b = wl.Lease(LIST, 'i000', 'n2/w1', 2, 'x', int((clock.t + 100) * 1000), 0, 0)
        self.assertEqual(v.finish(b, {}, complete=True, split=[('z', {'who': 'b'})]), 'exists')
        self.assertEqual(sorted(v.status()), ['i000', 'i000.a'])                # A's split, not B's
        self.assertEqual(v.items()['i000.a'], {'who': 'a'})

    def test_limits_refuse_the_split_and_write_nothing(self):
        w, f, clock = make(1, splits=1, max_items=3)
        a = w.claim('i000')
        before = len(f.rows)
        bad = [
            [],
            [('a', {})] * 2,                                  # the same suffix twice
            [('a b', {})],                                    # not a name
            [('x' * 33, {})],
            [(f's{k}', {}) for k in range(wl.MAX_SPLIT_CHILDREN + 1)],
            [(f's{k}', {}) for k in range(3)],                # 1 + 3 > max_items 3
            'ab',
        ]
        for split in bad:
            with self.assertRaises(wl.SplitRefused, msg=repr(split)[:40]):
                w.finish(a, {}, complete=True, split=split)
        with self.assertRaises(PayloadTooLarge):
            w.finish(a, {}, complete=True, split=[('a', {'x': 'y' * 5000})])
        with self.assertRaises(ValueError):
            w.finish(a, {}, complete=False, split=[('a', {})])
        self.assertEqual(len(f.rows), before)

    def test_the_bytes_of_one_split_are_capped_below_the_record_limit(self):
        w, f, clock = make(1, splits=1)
        a = w.claim('i000')
        many = [(f's{k}', {'x': 'y' * 3000}) for k in range(50)]               # 50 x 3 KB, over MAX_SPLIT_BYTES
        with self.assertRaises(wl.SplitRefused):
            w.finish(a, {}, complete=True, split=many)

    def test_a_child_may_split_again_until_the_depth_is_used_up(self):
        w, f, clock = make(1, splits=2)
        w.finish(w.claim('i000'), {}, complete=True, split=[('a', {})])
        w.finish(w.claim('i000.a'), {}, complete=True, split=[('b', {})])
        w.status()
        self.assertEqual(w.depth_of('i000.a.b'), 2)
        c = w.claim('i000.a.b')
        with self.assertRaises(wl.SplitRefused):
            w.finish(c, {}, complete=True, split=[('c', {})])
        self.assertEqual(w.finish(c, {}, complete=True), 'written')
        self.assertEqual(w.counts()['done'], 3)

    def test_a_restarted_node_writes_the_same_list_again_after_splits_exist(self):
        w, f, clock = make(2, splits=1)
        w.finish(w.claim('i000'), {}, complete=True, split=[('a', {})])
        v = other(w, 'n2/w1')
        v.splits = 1
        self.assertEqual(v.add_items({f'i{k:03d}': {'k': k} for k in range(2)}), {'written': 0, 'same': 2})
        self.assertEqual(sorted(v.status()), ['i000', 'i000.a', 'i001'])

    def test_a_split_is_the_same_record_when_a_finish_is_sent_twice(self):
        w, f, clock = make(1, splits=1)
        a = w.claim('i000')
        split = [('a', {'k': 1}), ('b', {'k': 2})]
        self.assertEqual(w.finish(a, {'n': 1}, complete=True, split=split), 'written')
        clock.t += 5                                                           # the resend carries a later finish time
        self.assertEqual(w.finish(a, {'n': 1}, complete=True, split=split), 'written')  # the same record: a resend
        self.assertEqual(w.counters['finish_resent'], 1)
        self.assertEqual(sorted(w.status()), ['i000', 'i000.a', 'i000.b'])


class SplitReviewFixes(unittest.TestCase):
    """What the independent review of the first version of splitting found."""

    def test_a_split_that_lands_between_two_reads_never_shows_a_sealed_parent_without_its_children(self):
        # The parent was sealed after the node had read the children but before it read the leases: the
        # node saw "1 of 1 done" and the whole job ended with the children unrun.  Now the children are
        # named on the seal, and the leases are read first.  The split is made at every point of a status
        # call: before it, and after each of its reads.
        for fire_at in (0, 1, 2, 3):
            with self.subTest(fire_at=fire_at):
                w, f, clock = make(1, splits=1)
                v = other(w, 'n2/w1')
                v.splits = 1
                a = v.claim('i000')
                calls, fired = [], []
                real_q, real_g = w._query, w.store.get_bytes

                def fire():
                    if len(calls) == fire_at and not fired:
                        fired.append(1)
                        v.finish(a, {}, complete=True, split=[('a', {}), ('b', {})])

                def q(kind):
                    r = real_q(kind)
                    calls.append(kind)
                    fire()
                    return r

                def g(name):
                    r = real_g(name)
                    calls.append(name)
                    fire()
                    return r
                fire()                                    # fire_at 0: before the first read
                w._query, w.store.get_bytes = q, g
                st = w.status()
                w._query, w.store.get_bytes = real_q, real_g
                sees_children = sorted(st) == ['i000', 'i000.a', 'i000.b']
                self.assertEqual(st['i000'].state == 'done', sees_children)                # done only with its children
                self.assertFalse(all(s.state == 'done' for s in st.values()))             # never "settled"
                if not fired:                                                              # the split after the last read
                    v.finish(a, {}, complete=True, split=[('a', {}), ('b', {})])
                self.assertEqual(sorted(w.status()), ['i000', 'i000.a', 'i000.b'])        # and the next look sees them

    def test_the_seal_names_the_children_and_each_child_is_read_once(self):
        w, f, clock = make(1, splits=1)
        w.finish(w.claim('i000'), {}, complete=True, split=[('a', {}), ('b', {})])
        v = other(w, 'n2/w1')
        v.splits = 1
        reads = []
        real = v.store.get_bytes
        v.store.get_bytes = lambda name: (reads.append(name), real(name))[1]
        v.status()
        v.status()
        v.status()
        self.assertEqual(sorted(n for n in reads if '/child/' in n), [f'{PK}/child/i000.a', f'{PK}/child/i000.b'])

    def test_a_resend_of_a_split_whose_record_landed_is_not_refused_by_limits_that_moved(self):
        w, f, clock = make(1, splits=1, max_items=3)
        a = w.claim('i000')
        real = w._write_children
        w._write_children = lambda *x: (_ for _ in ()).throw(S3Transient('throttled'))
        split = [('a', {}), ('b', {})]
        with self.assertRaises(S3Transient):
            w.finish(a, {}, complete=True, split=split)                       # the record landed, the children did not
        w._write_children = real
        w.max_items = 2                                                       # the list is "full" now
        clock.t += 5
        self.assertEqual(w.finish(a, {}, complete=True, split=split), 'written')    # still the same split
        self.assertEqual(sorted(w.status()), ['i000', 'i000.a', 'i000.b'])

    def test_children_found_late_never_lower_the_depth_of_ones_seen_before(self):
        w, f, clock = make(1, splits=1)
        w.finish(w.claim('i000'), {}, complete=True, split=[('a', {})])
        w.status()
        self.assertEqual(w.split_left('i000.a'), 0)
        w._scan()                                                              # a second look changes nothing
        self.assertEqual(w.split_left('i000.a'), 0)


class StateMachineRegressions(unittest.TestCase):
    """Regressions for SM-BUG-08 in work_list.py."""

    def test_renew_cannot_resurrect_released_lease(self):
        w, f, clock = make(1)
        lease = w.claim('i000')
        self.assertTrue(w.release(lease))
        self.assertFalse(w.renew(lease))
        self.assertEqual(w.status()['i000'].state, 'expired')

    def test_add_items_refuses_to_verify_when_concurrent_writer_added_extra_item(self):
        from unittest import mock
        w, f, clock = make(0)
        orig_put = w._put_once

        def inject_extra(name, body):
            res = orig_put(name, body)
            if name.endswith('/manifest/list'):
                orig_put(w._name('item', 'extra'), wl._dumps({'id': 'extra', 'payload': {'k': 99}}))
            return res

        with mock.patch.object(w, '_put_once', side_effect=inject_extra):
            with self.assertRaises(wl.ListIncomplete):
                w.add_items({'i000': {'k': 0}})
        self.assertFalse(w._verified)


if __name__ == '__main__':
    unittest.main()
