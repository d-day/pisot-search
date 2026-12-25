### t = 14, root level, relative to the baseline (its 301 surviving A_1)

| L | case | A_1 before | A_1 after | branches before | branches after | A_1 left | t=13 hours | hours left, by A_1 | hours left, by branches |
|---|---|---|---|---|---|---|---|---|---|
| 8 | A0 | 7 | 0 | 7 | 0 | - | 53.1 | 0.0 | 0.0 |
| 8 | B0 | 9 | 0 | 17 | 0 | - | 0.0 | 0.0 | 0.0 |
| 8 | B1 | 5 | 0 | 5 | 0 | - | 72.9 | 0.0 | 0.0 |
| 7 | A0 | 11 | 0 | 18 | 0 | - | 59.2 | 0.0 | 0.0 |
| 7 | A1 | 12 | 0 | 23 | 0 | - | 410.2 | 0.0 | 0.0 |
| 7 | B0 | 12 | 0 | 23 | 0 | - | 0.0 | 0.0 | 0.0 |
| 7 | B1 | 14 | 0 | 20 | 0 | - | 87.5 | 0.0 | 0.0 |
| 6 | A0 | 12 | 5 | 29 | 5 | 39..43 | 37.2 | 15.5 | 6.4 |
| 6 | A1 | 15 | 5 | 72 | 8 | 35..39 | 206.0 | 68.7 | 22.9 |
| 6 | B0 | 13 | 4 | 42 | 4 | 34..37 | 100.5 | 30.9 | 9.6 |
| 6 | B1 | 16 | 2 | 55 | 2 | 31..32 | 62.2 | 7.8 | 2.3 |
| 5 | A0 | 13 | 7 | 36 | 12 | 30..36 | 15.2 | 8.2 | 5.1 |
| 5 | A1 | 16 | 10 | 88 | 36 | 26..35 | 85.5 | 53.4 | 35.0 |
| 5 | B0 | 12 | 7 | 46 | 13 | 25..31 | 36.2 | 21.1 | 10.2 |
| 5 | B1 | 15 | 7 | 86 | 13 | 22..28 | 35.5 | 16.6 | 5.4 |
| 4 | A0 | 11 | 8 | 39 | 13 | 22..29 | no ledger entry |  |  |
| 4 | A1 | 15 | 12 | 83 | 50 | 18..29 | 19.8 | 15.8 | 11.9 |
| 4 | B0 | 10 | 7 | 48 | 13 | 18..24 | 13.5 | 9.5 | 3.7 |
| 4 | B1 | 14 | 9 | 89 | 31 | 15..23 | no ledger entry |  |  |
| 3 | A0 | 9 | 7 | 31 | 13 | 15..21 | no ledger entry |  |  |
| 3 | A1 | 12 | 11 | 64 | 48 | 12..22 | no ledger entry |  |  |
| 3 | B0 | 8 | 6 | 39 | 13 | 12..17 | no ledger entry |  |  |
| 3 | B1 | 12 | 8 | 74 | 32 | 10..17 | no ledger entry |  |  |
| 2 | A0 | 5 | 4 | 14 | 6 | 10..13 | no ledger entry |  |  |
| 2 | A1 | 8 | 6 | 33 | 26 | 8..13 | no ledger entry |  |  |
| 2 | B0 | 6 | 2 | 18 | 4 | 8..9 | no ledger entry |  |  |
| 2 | B1 | 9 | 6 | 47 | 25 | 6..11 | no ledger entry |  |  |
| all | | 301 | 133 | 1146 | 367 | | 1294.5 | 247.4 | 112.3 |

Unweighted: A_1 (sum over cells) 301 -> 133, factor 2.26; branches 1146 -> 367, factor 3.12.
Weighted by t = 13 hours (cells with a ledger entry, 1294 h): 247.4 h left by A_1 (factor 5.2), 112.3 h left by branches (factor 11.5).

### t = 14, level 2: (A_1, A_2) pairs on the branches that survive the root level

| L | case | surviving (mask, A_1) | with a finished level-2 run | closed completely | admissible A_2 (finished runs) | A_2 left | factor on finished runs |
|---|---|---|---|---|---|---|---|
| 6 | A0 | 5 | 5 | 0 | 789 | 60 | 13.2 |
| 6 | A1 | 8 | 8 | 0 | 1274 | 68 | 18.7 |
| 6 | B0 | 4 | 4 | 0 | 640 | 21 | 30.5 |
| 6 | B1 | 2 | 2 | 0 | 324 | 4 | 81.0 |
| 5 | A0 | 12 | 12 | 0 | 1588 | 135 | 11.8 |
| 5 | A1 | 36 | 35 | 0 | 4664 | 339 | 13.8 |
| 5 | B0 | 13 | 13 | 0 | 1744 | 88 | 19.8 |
| 5 | B1 | 13 | 10 | 0 | 1356 | 95 | 14.3 |
| 4 | A0 | 14 | 10 | 0 | 1056 | 112 | 9.4 |
| 4 | A1 | 54 | 1 | 0 | 109 | 7 | 15.6 |
| 4 | B0 | 13 | 0 | 0 | 0 | 0 | - |
| 4 | B1 | 32 | 0 | 0 | 0 | 0 | - |
| 6 | all | 19 | 19 | 0 | 3027 | 153 | 19.8 |
| 5 | all | 74 | 70 | 0 | 9352 | 657 | 14.2 |
| 4 | all | 113 | 11 | 0 | 1165 | 119 | 9.8 |

### t = 14, root level, full range of A_1 (no baseline used)

| L | case | A_1 before | A_1 after | branches before | branches after | A_1 left | re-check |
|---|---|---|---|---|---|---|---|
| 9 | A0 | 184 | 0 | 1472 | 0 | - | passed |
| 9 | A1 | 193 | 0 | 1544 | 0 | - | passed |
| 9 | B0 | 193 | 0 | 1544 | 0 | - | passed |
| 9 | B1 | 202 | 0 | 1616 | 0 | - | passed |
| 8 | A0 | 167 | 0 | 1336 | 0 | - | passed |
| 8 | A1 | 175 | 0 | 1400 | 0 | - | passed |
| 8 | B0 | 175 | 0 | 1400 | 0 | - | passed |
| 8 | B1 | 183 | 0 | 1464 | 0 | - | passed |
| 7 | A0 | 150 | 1 | 1200 | 1 | 46 | passed |
| 7 | A1 | 157 | 0 | 1256 | 0 | - | passed |
| 7 | B0 | 157 | 0 | 1256 | 0 | - | passed |
| 7 | B1 | 164 | 0 | 1312 | 0 | - | passed |
| 6 | A0 | 131 | 5 | 1048 | 5 | 39..43 | passed |
| 6 | A1 | 137 | 5 | 1096 | 8 | 35..39 | passed |
| 6 | B0 | 137 | 4 | 1096 | 4 | 34..37 | passed |
| 6 | B1 | 143 | 2 | 1144 | 2 | 31..32 | passed |
| 5 | A0 | 112 | 7 | 896 | 12 | 30..36 | passed |
| 5 | A1 | 117 | 10 | 936 | 36 | 26..35 | passed |
| 5 | B0 | 117 | 7 | 936 | 13 | 25..31 | passed |
| 5 | B1 | 122 | 7 | 976 | 13 | 22..28 | passed |
| 4 | A0 | 91 | 9 | 728 | 14 | 21..29 | passed |
| 4 | A1 | 95 | 14 | 760 | 54 | 17..29, 33 | passed |
| 4 | B0 | 95 | 7 | 760 | 13 | 18..24 | passed |
| 4 | B1 | 99 | 10 | 792 | 32 | 13, 15..23 | passed |
| 3 | A0 | 70 | 7 | 560 | 13 | 15..21 | passed |
| 3 | A1 | 73 | 11 | 584 | 48 | 12..22 | passed |
| 3 | B0 | 73 | 6 | 584 | 13 | 12..17 | passed |
| 3 | B1 | 76 | 8 | 608 | 32 | 10..17 | passed |
| 2 | A0 | 47 | 4 | 376 | 7 | 10..13 | passed |
| 2 | A1 | 49 | 6 | 392 | 26 | 8..13 | passed |
| 2 | B0 | 49 | 2 | 392 | 4 | 8..9 | passed |
| 2 | B1 | 51 | 6 | 408 | 25 | 6..11 | passed |

### t = 15, root level, full range of A_1 (no baseline used)

| L | case | A_1 before | A_1 after | branches before | branches after | A_1 left | re-check |
|---|---|---|---|---|---|---|---|
| 9 | A0 | 202 | 0 | 1616 | 0 | - | passed |
| 9 | A1 | 211 | 0 | 1688 | 0 | - | passed |
| 9 | B0 | 211 | 0 | 1688 | 0 | - | passed |
| 9 | B1 | 220 | 0 | 1760 | 0 | - | passed |
| 8 | A0 | 183 | 0 | 1464 | 0 | - | passed |
| 8 | A1 | 191 | 0 | 1528 | 0 | - | passed |
| 8 | B0 | 191 | 0 | 1528 | 0 | - | passed |
| 8 | B1 | 199 | 0 | 1592 | 0 | - | passed |
| 7 | A0 | 164 | 7 | 1312 | 7 | 49..55 | passed |
| 7 | A1 | 171 | 1 | 1368 | 1 | 46 | passed |
| 7 | B0 | 171 | 2 | 1368 | 2 | 44..45 | passed |
| 7 | B1 | 178 | 0 | 1424 | 0 | - | passed |

### t = 15, level 2: (A_1, A_2) pairs on the branches that survive the root level

| L | case | surviving (mask, A_1) | with a finished level-2 run | closed completely | admissible A_2 (finished runs) | A_2 left | factor on finished runs |
|---|---|---|---|---|---|---|---|
| 7 | A0 | 7 | 6 | 0 | 1182 | 79 | 15.0 |
| 7 | A1 | 1 | 1 | 0 | 200 | 55 | 3.6 |
| 7 | B0 | 2 | 2 | 0 | 402 | 6 | 67.0 |
| 7 | all | 10 | 9 | 0 | 1784 | 140 | 12.7 |

### t = 16, root level, full range of A_1 (no baseline used)

| L | case | A_1 before | A_1 after | branches before | branches after | A_1 left | re-check |
|---|---|---|---|---|---|---|---|
| 11 | A0 | 258 | 0 | 2064 | 0 | - | passed |
| 11 | A1 | 269 | 0 | 2152 | 0 | - | passed |
| 11 | B0 | 269 | 0 | 2152 | 0 | - | passed |
| 11 | B1 | 280 | 0 | 2240 | 0 | - | passed |
| 10 | A0 | 239 | 0 | 1912 | 0 | - | passed |
| 10 | A1 | 249 | 0 | 1992 | 0 | - | passed |
| 10 | B0 | 249 | 0 | 1992 | 0 | - | passed |
| 10 | B1 | 259 | 0 | 2072 | 0 | - | passed |
| 9 | A0 | 220 | 0 | 1760 | 0 | - | passed |
| 9 | A1 | 229 | 2 | 1832 | 2 | 59, 62 | passed |
| 9 | B0 | 229 | 0 | 1832 | 0 | - | passed |
| 9 | B1 | 238 | 1 | 1904 | 1 | 50 | passed |
| 8 | A0 | 199 | 7 | 1592 | 7 | 57..58, 61..63, 66, 69 | passed |
| 8 | A1 | 207 | 3 | 1656 | 4 | 49..50, 61 | passed |
| 8 | B0 | 207 | 2 | 1656 | 2 | 49..50 | passed |
| 8 | B1 | 215 | 0 | 1720 | 0 | - | passed |
| 7 | A0 | 178 | 12 | 1424 | 16 | 46..57 | passed |
| 7 | A1 | 185 | 16 | 1480 | 30 | 39..41, 43..54, 57 | passed |
| 7 | B0 | 185 | 15 | 1480 | 22 | 39..53 | passed |
| 7 | B1 | 192 | 18 | 1536 | 28 | 32..33, 36..50, 57 | passed |

### t = 17, root level, full range of A_1 (no baseline used)

| L | case | A_1 before | A_1 after | branches before | branches after | A_1 left | re-check |
|---|---|---|---|---|---|---|---|
| 11 | A0 | 280 | 3 | 2240 | 3 | 94..96 | passed |
| 11 | A1 | 291 | 0 | 2328 | 0 | - | passed |
| 11 | B0 | 291 | 0 | 2328 | 0 | - | passed |
| 11 | B1 | 302 | 0 | 2416 | 0 | - | passed |
| 10 | A0 | 259 | 0 | 2072 | 0 | - | passed |
| 10 | A1 | 269 | 1 | 2152 | 1 | 308 | passed |
| 10 | B0 | 269 | 0 | 2152 | 0 | - | passed |
| 10 | B1 | 279 | 4 | 2232 | 4 | 61..63, 306 | passed |
| 9 | A0 | 238 | 4 | 1904 | 4 | 68..70, 275 | passed |
| 9 | A1 | 247 | 5 | 1976 | 10 | 59..63 | passed |
| 9 | B0 | 247 | 3 | 1976 | 6 | 59..61 | passed |
| 9 | B1 | 256 | 2 | 2048 | 2 | 50..51 | passed |
| 8 | A0 | 215 | 13 | 1720 | 13 | 57..58, 60..70 | passed |
| 8 | A1 | 223 | 11 | 1784 | 11 | 49..50, 52, 56..62, 67 | passed |
| 8 | B0 | 223 | 13 | 1784 | 21 | 49..50, 52..61, 63 | passed |
| 8 | B1 | 231 | 19 | 1848 | 27 | 41..58, 230 | passed |
| 7 | A0 | 192 | 192 | 1536 | 392 | 46..237 (not finished, counted as alive: masks [0, 1]) | passed |
| 7 | A1 | 199 | 199 | 1592 | 1401 | 39..237 (not finished, counted as alive: masks [0, 2, 3, 4, 5, 6, 7]) | passed |

### Re-checks

| node | t | certificates checked | failed | claims checked | uncovered | wall s | processes | result |
|---|---|---|---|---|---|---|---|---|
| aws-east1 | 16 | 205249 | 0 | 64 | 0 | 1148 | 16 | passed |
| aws-east1 | 17 | 674317 | 0 | 43 | 0 | 1869 | 30 | passed |
| aws-east2 | 17 | 582965 | 0 | 110 | 0 | 724 | 30 | passed |
| aws-west2 | 15 | 436457 | 0 | 117 | 0 | 745 | 30 | passed |
| | | level 2: 9 (cell, mask, A_1) with checked claims; 0 closed completely; (A_1, A_2) pairs 1784 admissible, 140 left open | | | | | | |
| aws-west2 | 16 | 979764 | 0 | 119 | 0 | 1088 | 16 | passed |
| gcs-cent1 | 14 | 3573077 | 0 | 530 | 0 | 3232 | 30 | passed |
| | | level 2: 100 (cell, mask, A_1) with checked claims; 0 closed completely; (A_1, A_2) pairs 13544 admissible, 929 left open | | | | | | |
