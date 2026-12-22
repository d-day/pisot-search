# ASTRA walk reference (vendored, unchanged except line endings)

Copied from `ASTRA-batch1.zip` (SHA-256 `00d1ab2f4ad62a763d7735c7c5a75e1437e6602cac2655988246c4d1a475f2a6`,
stored in parts in PR #67). Hashes as listed in that archive's `SHA256SUMS`
(computed before CRLF→LF normalisation):

| File | SHA-256 |
|---|---|
| `proof.py` | `71adba956458a9940af2355cb2a04c61e11a88424d503cd68f40e04f3e8e1e4e` |
| `independent.py` | `5029272a30f8a2cf372a1219088b9c180ad330c5dc9cf125bf3411edfefe435d` |
| `../astra_walk.h` | `020c025b83875abb811fc1f22c168e17f860466f1372432e862b2d07a31e025e` |

`independent.py` is the corrected checker (the terminal reflection includes the final L).
Its mathematical premises (Foundations.md, Methods.md, kernel.md in the archive) have not yet
been independently reviewed. Nothing here is on the proof path until they are.
