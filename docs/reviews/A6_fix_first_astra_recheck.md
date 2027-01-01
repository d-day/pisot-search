# A.6 ASTRA re-check of `#958`

> [!CAUTION]
> **TL;DR** Keep proof use at `t = 14` rejected.\
> This review checks the changes since [the first review](https://github.com/d-day/pisot-search/pull/972).\
> The routing and evidence checks are in progress.

## Scope and provenance

The [reviewed head](https://github.com/d-day/pisot-search/tree/c30f21aa7986a52ab89720247703008a1ccce372) includes a merge of `main`.\
From `8f56c383` to that merge (`121567a2`), the enumerator, Python switch registry, A.6 tests and two design notes have no net change.

- **`fdaef447`** contains the C changes and the `test_j_*` additions.
- **`cfe8ba36`** changes tests and the Python description.
- **`c30f21aa`** changes tests and both design notes.

All three commits have the same `enum_q.c` blob, `4f636fdb`.\
This verifies the split of changes. Git alone cannot establish which model wrote them.

<!-- next -->
