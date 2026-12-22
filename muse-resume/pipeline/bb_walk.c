// bb_walk: the branch-and-bound loop of pisot_solver._lll_certify, in C.
//
// Opt-in (pisot_solver bb_engine='c'); the Python loop stays the default. pisot_solver
// builds the tables, this walks the box and prints every leaf it reaches; pisot_solver
// then does the exact leaf check and the root test, as before. Nothing here decides a
// survivor on its own: a leaf that is printed is only a leaf to check.
//
// One thread. The walk is the Python loop step for step: the same double arithmetic in
// the same order (build with -ffp-contract=off, so no fused multiply-add), the same node
// count, the same budget rule (stop when the count passes max_nodes) and the same leaf
// order.
//
// Several threads. A thread that walks a node hands a child subtree to the shared stack
// when another thread is waiting for work, instead of walking it itself. Every node is
// still counted once. Two things differ from one thread:
//   * Each thread adds its count to the shared total in batches (at most 4096 nodes, and
//     at most max_nodes / (16 * threads)), so a walk that is cut by the budget can pass it
//     by up to a batch per thread. A walk that finishes reports the exact total, and the
//     budget is said to be hit exactly when that total is above max_nodes, as in Python.
//   * The running sums of a handed-over subtree start from one addition, not from the
//     chain of additions and subtractions the single walk has behind it. The sums can
//     differ in the last bits, so a node that sits within rounding of the pruning line
//     (-1e-6) can be kept by one and cut by the other. No point of the simplex is lost
//     either way: the line leaves 1e-6 of room and rounding is far smaller.
//
// Input on stdin, whitespace separated (doubles as C99 hex floats, from float.hex()):
//   dim max_nodes threads
//   lo_0 hi_0 ... lo_{dim-1} hi_{dim-1}
//   G[j][k]       (dim+1) x dim
//   c[j]          dim+1
//   rem[j][k]     (dim+1) x (dim+1)
// Output on stdout, flushed after every line:
//   L <nodes so far> m_0 ... m_{dim-1}    one line per leaf
//   E <nodes> <budget_hit>                at the end
// The caller may kill the process after any leaf (pisot_solver's first_hit).
#include <pthread.h>
#include <signal.h>
#include <stdatomic.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>
#ifdef __linux__
#include <sys/prctl.h>
#endif

typedef long long ll;

static int dim, D1, threads, single;
static ll max_nodes, batch;
static ll *lo, *hi;
static double *G, *c0, *rem;       // G[j*dim+k], rem[j*D1+k]
static atomic_llong shared_nodes;  // several threads: nodes counted so far, in batches
static atomic_int budget_hit;
static pid_t parent;
static pthread_mutex_t out_mu = PTHREAD_MUTEX_INITIALIZER;

typedef struct {
    ll count;    // one thread: nodes so far. Several: nodes not yet in shared_nodes
    ll *mv;
    double *cur;
} walker;

// ---- the shared stack of subtrees (several threads only) ----
typedef struct { int depth; ll *mv; double *cur; } item;
static item *q;
static ll q_n, q_cap;
static int q_idle, q_done, split_below;   // split_below: only nodes above it hand work on
static atomic_int idle_now;               // copy of q_idle the walk may read unlocked
static atomic_llong q_len;
static pthread_mutex_t q_mu = PTHREAD_MUTEX_INITIALIZER;
static pthread_cond_t q_cv = PTHREAD_COND_INITIALIZER;

static void die(const char *msg) { fprintf(stderr, "bb_walk: %s\n", msg); exit(2); }

static void *xmalloc(size_t n) {
    void *p = malloc(n ? n : 1);
    if (!p) die("out of memory");
    return p;
}

static void push(int depth, const ll *mv, const double *cur) {
    item it = {depth, xmalloc(dim * sizeof(ll)), xmalloc(D1 * sizeof(double))};
    memcpy(it.mv, mv, dim * sizeof(ll));
    memcpy(it.cur, cur, D1 * sizeof(double));
    pthread_mutex_lock(&q_mu);
    if (q_n == q_cap) {
        q_cap = q_cap ? 2 * q_cap : 256;
        q = realloc(q, q_cap * sizeof(item));
        if (!q) die("out of memory");
    }
    q[q_n++] = it;
    atomic_store(&q_len, q_n);
    pthread_cond_signal(&q_cv);
    pthread_mutex_unlock(&q_mu);
}

static void emit_leaf(ll n, const ll *mv) {
    pthread_mutex_lock(&out_mu);
    printf("L %lld", n);
    for (int k = 0; k < dim; k++) printf(" %lld", mv[k]);
    putchar('\n');
    fflush(stdout);
    pthread_mutex_unlock(&out_mu);
}

// Several threads: move this thread's count into the shared total.
static void flush_count(walker *w) {
    ll tot = atomic_fetch_add(&shared_nodes, w->count) + w->count;
    w->count = 0;
    if (tot > max_nodes) atomic_store(&budget_hit, 1);
    if (getppid() != parent) _exit(4);   // the caller is gone: stop working
}

static void rec(walker *w, int k) {
    if (atomic_load_explicit(&budget_hit, memory_order_relaxed)) return;
    ll n = ++w->count;
    if (single) {                        // exactly Python: count, then stop if over
        if (n > max_nodes) { atomic_store(&budget_hit, 1); return; }
        if ((n & 0xFFFFF) == 0 && getppid() != parent) _exit(4);
    } else {
        if (n >= batch) flush_count(w);
        if (atomic_load_explicit(&budget_hit, memory_order_relaxed)) return;
    }
    if (k == dim) {
        emit_leaf(single ? n : atomic_load(&shared_nodes) + w->count, w->mv);
        return;
    }
    double *cur = w->cur;
    const double *g = G + k;             // G[j][k] = g[j*dim]
    const double *r = rem + k + 1;       // rem[j][k+1] = r[j*D1]
    const int may_split = !single && k < split_below;
    for (ll val = lo[k]; val <= hi[k]; val++) {
        const double v = (double)val;
        int ok = 1;
        for (int j = 0; j < D1; j++) {
            double s = cur[j] + g[j * dim] * v;
            s = s + r[j * D1];
            if (s <= -1e-6) { ok = 0; break; }
        }
        if (!ok) continue;
        w->mv[k] = val;
        for (int j = 0; j < D1; j++) cur[j] += g[j * dim] * v;
        if (may_split && atomic_load_explicit(&idle_now, memory_order_relaxed) > 0
                && atomic_load_explicit(&q_len, memory_order_relaxed) < threads)
            push(k + 1, w->mv, cur);     // a waiting thread walks this child
        else
            rec(w, k + 1);
        for (int j = 0; j < D1; j++) cur[j] -= g[j * dim] * v;
    }
}

static void *worker(void *arg) {
    (void)arg;
    walker w = {0, xmalloc(dim * sizeof(ll)), xmalloc(D1 * sizeof(double))};
    pthread_mutex_lock(&q_mu);
    for (;;) {
        while (q_n == 0 && !q_done) {
            q_idle++;
            atomic_store(&idle_now, q_idle);
            if (q_idle == threads) {     // nobody is walking and nothing is left
                q_done = 1;
                pthread_cond_broadcast(&q_cv);
                break;
            }
            pthread_cond_wait(&q_cv, &q_mu);
            q_idle--;
            atomic_store(&idle_now, q_idle);
        }
        if (q_n == 0) break;
        item it = q[--q_n];
        atomic_store(&q_len, q_n);
        pthread_mutex_unlock(&q_mu);
        memcpy(w.mv, it.mv, dim * sizeof(ll));
        memcpy(w.cur, it.cur, D1 * sizeof(double));
        free(it.mv);
        free(it.cur);
        rec(&w, it.depth);
        pthread_mutex_lock(&q_mu);
    }
    pthread_mutex_unlock(&q_mu);
    atomic_fetch_add(&shared_nodes, w.count);
    free(w.mv);
    free(w.cur);
    return NULL;
}

// ---- input ----
static char *buf, *pos;
static char *tok(void) {
    while (*pos == ' ' || *pos == '\n' || *pos == '\r' || *pos == '\t') pos++;
    if (!*pos) die("the input ended early");
    char *s = pos;
    while (*pos && *pos != ' ' && *pos != '\n' && *pos != '\r' && *pos != '\t') pos++;
    if (*pos) *pos++ = 0;
    return s;
}
static ll rd_ll(void) {
    char *end, *s = tok();
    ll v = strtoll(s, &end, 10);
    if (*end || end == s) die("a whole number was expected");
    return v;
}
static double rd_d(void) {
    char *end, *s = tok();
    double v = strtod(s, &end);
    if (*end || end == s || v != v) die("a number was expected");
    return v;
}

int main(void) {
    parent = getppid();
#ifdef __linux__
    prctl(PR_SET_PDEATHSIG, SIGKILL);    // die with the caller, not after it
    if (getppid() != parent) return 4;
#endif
    size_t cap = 1 << 16, len = 0, got;
    buf = xmalloc(cap);
    while ((got = fread(buf + len, 1, cap - len - 1, stdin)) > 0) {
        len += got;
        if (len + 1 >= cap) {
            cap *= 2;
            buf = realloc(buf, cap);
            if (!buf) die("out of memory");
        }
    }
    buf[len] = 0;
    pos = buf;
    ll d = rd_ll();
    max_nodes = rd_ll();
    ll th = rd_ll();
    if (d < 1 || d > 512 || max_nodes < 0 || th < 1 || th > 1024) die("bad first line");
    dim = (int)d;
    D1 = dim + 1;
    threads = (int)th;
    lo = xmalloc(dim * sizeof(ll));
    hi = xmalloc(dim * sizeof(ll));
    G = xmalloc((size_t)D1 * dim * sizeof(double));
    c0 = xmalloc(D1 * sizeof(double));
    rem = xmalloc((size_t)D1 * D1 * sizeof(double));
    const ll big = 1LL << 52;            // (double)val must be exact
    for (int k = 0; k < dim; k++) {
        lo[k] = rd_ll();
        hi[k] = rd_ll();
        if (lo[k] < -big || hi[k] > big) die("a range is too large");
    }
    for (int j = 0; j < D1; j++) for (int k = 0; k < dim; k++) G[j * dim + k] = rd_d();
    for (int j = 0; j < D1; j++) c0[j] = rd_d();
    for (int j = 0; j < D1; j++) for (int k = 0; k < D1; k++) rem[j * D1 + k] = rd_d();

    ll total;
    int hit;
    split_below = dim - 4;               // a subtree handed on is at least 4 levels deep
    if (threads == 1 || split_below < 1) {
        single = 1;
        walker w = {0, xmalloc(dim * sizeof(ll)), xmalloc(D1 * sizeof(double))};
        memset(w.mv, 0, dim * sizeof(ll));
        memcpy(w.cur, c0, D1 * sizeof(double));
        rec(&w, 0);
        total = w.count;
        hit = atomic_load(&budget_hit);
    } else {
        batch = max_nodes / (16LL * threads);
        if (batch < 1) batch = 1;
        if (batch > 4096) batch = 4096;
        ll *mv0 = xmalloc(dim * sizeof(ll));
        memset(mv0, 0, dim * sizeof(ll));
        push(0, mv0, c0);
        pthread_t *tid = xmalloc(threads * sizeof(pthread_t));
        for (int i = 0; i < threads; i++)
            if (pthread_create(&tid[i], NULL, worker, NULL)) die("cannot start a thread");
        for (int i = 0; i < threads; i++) pthread_join(tid[i], NULL);
        total = atomic_load(&shared_nodes);
        // A finished walk: the budget was passed exactly when the total says so.
        hit = atomic_load(&budget_hit) || total > max_nodes;
    }
    pthread_mutex_lock(&out_mu);
    printf("E %lld %d\n", total, hit);
    fflush(stdout);
    pthread_mutex_unlock(&out_mu);
    return 0;
}
