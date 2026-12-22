// Runs ASTRA's own optimiser (discover.cjs from docs/ASTRA-branches.zip, unchanged) on other cells.
// usage: node discover_low.cjs <path to discover.cjs> <nmin> <nmax> <out.json>
const fs = require('fs')
const [src, nmin, nmax, out] = process.argv.slice(2)
const text = fs.readFileSync(src, 'utf8')
const head = text.slice(0, text.indexOf('const rows=[]'))
const { old, extra } = new Function(head + ';return {old, extra}')()
const rows = []
for (let n = +nmin; n <= +nmax; n++) for (let d = 0; d <= 1; d++) {
  let found = false
  outer: for (let L = 2; L <= 30; L++) {
    const list = []
    for (const f of [0, 1]) {
      if (n - 2 * f < 1) continue
      let r
      for (const k of [12, 8, 16, 20, 24, 4, 10, 14, 18, 22, 26, 28, 30]) {
        let a
        try { a = old(n, d, L, f, n + k) } catch (e) { continue }
        if (a.z < -.01 && a.slope < -.01) { r = a; break }
      }
      if (r) { list.push(r); continue }
      if (d || f || n % 2) continue outer
      for (const g4 of [0, 1]) {
        let b
        for (const k of [20, 14, 16, 18, 24, 22, 26, 28, 12]) {
          let a
          try { a = extra(n, d, L, f, g4, n + k) } catch (e) { continue }
          if (a.z < -.01 && a.slope < -.01) { b = a; break }
        }
        if (!b) continue outer
        list.push(b)
      }
    }
    console.log(n, d, L, list.map(x => x.z.toFixed(3)).join(' '))
    rows.push(...list); found = true; break
  }
  if (!found) console.log(n, d, 'none up to L = 30')
}
fs.writeFileSync(out, JSON.stringify(rows, null, 1))
