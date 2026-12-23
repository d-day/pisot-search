//! A strict parser for the plain record lines.  It accepts only a subset of JSON (integers without
//! leading zeros, sign or exponent problems; strings without escapes or control characters; the known
//! fields, each at most once; no duplicate keys in nested objects) and returns None for everything else,
//! which then goes to serde_json, the reference parser.  For every line it accepts, the result is the
//! `Rec` that serde_json would build (CERTCHECK_MODE=both compares the two on every line).
use crate::Rec;
use std::collections::BTreeMap;

struct P<'a> {
    b: &'a [u8],
    i: usize,
}
impl<'a> P<'a> {
    #[inline]
    fn ws(&mut self) {
        while self.i < self.b.len() && matches!(self.b[self.i], b' ' | b'\t' | b'\n' | b'\r') {
            self.i += 1;
        }
    }
    #[inline]
    fn eat(&mut self, c: u8) -> Option<()> {
        self.ws();
        if self.i < self.b.len() && self.b[self.i] == c {
            self.i += 1;
            Some(())
        } else {
            None
        }
    }
    #[inline]
    fn peek(&mut self) -> Option<u8> {
        self.ws();
        self.b.get(self.i).copied()
    }
    /// a string without escapes or control characters
    fn str(&mut self) -> Option<&'a str> {
        self.eat(b'"')?;
        let s = self.i;
        while self.i < self.b.len() {
            let c = self.b[self.i];
            if c == b'"' {
                let out = std::str::from_utf8(&self.b[s..self.i]).ok()?;
                self.i += 1;
                return Some(out);
            }
            if c == b'\\' || c < 0x20 {
                return None;
            }
            self.i += 1;
        }
        None
    }
    /// a JSON integer:  -?(0|[1-9][0-9]*)  not followed by '.', 'e' or 'E', within i64
    fn int(&mut self) -> Option<i64> {
        self.ws();
        let s = self.i;
        if self.i < self.b.len() && self.b[self.i] == b'-' {
            self.i += 1;
        }
        let d0 = self.i;
        while self.i < self.b.len() && self.b[self.i].is_ascii_digit() {
            self.i += 1;
        }
        let nd = self.i - d0;
        if nd == 0 || nd > 18 || (nd > 1 && self.b[d0] == b'0') {
            return None;
        }
        if self.i < self.b.len() && matches!(self.b[self.i], b'.' | b'e' | b'E') {
            return None;
        }
        let v: i64 = std::str::from_utf8(&self.b[s..self.i]).ok()?.parse().ok()?;
        // serde_json reads "-0" as the float -0.0, which an integer field refuses
        if v == 0 && d0 != s {
            return None;
        }
        Some(v)
    }
    fn null(&mut self) -> bool {
        self.ws();
        if self.b[self.i..].starts_with(b"null") {
            self.i += 4;
            true
        } else {
            false
        }
    }
    fn arr<T>(&mut self, mut f: impl FnMut(&mut Self) -> Option<T>) -> Option<Vec<T>> {
        self.eat(b'[')?;
        let mut v = Vec::new();
        if self.peek()? == b']' {
            self.i += 1;
            return Some(v);
        }
        loop {
            v.push(f(self)?);
            match self.peek()? {
                b',' => self.i += 1,
                b']' => {
                    self.i += 1;
                    return Some(v);
                }
                _ => return None,
            }
        }
    }
    /// an object with string keys; a repeated key gives None
    fn map<T>(&mut self, mut f: impl FnMut(&mut Self) -> Option<T>) -> Option<BTreeMap<String, T>> {
        self.eat(b'{')?;
        let mut m = BTreeMap::new();
        if self.peek()? == b'}' {
            self.i += 1;
            return Some(m);
        }
        loop {
            let k = self.str()?;
            self.eat(b':')?;
            let v = f(self)?;
            if m.insert(k.to_string(), v).is_some() {
                return None;
            }
            match self.peek()? {
                b',' => self.i += 1,
                b'}' => {
                    self.i += 1;
                    return Some(m);
                }
                _ => return None,
            }
        }
    }
    fn pair(&mut self) -> Option<[i64; 2]> {
        let v = self.arr(|p| p.int())?;
        if v.len() != 2 {
            return None;
        }
        Some([v[0], v[1]])
    }
}

/// Some(rec) only for lines that serde_json would turn into exactly this `Rec`.
pub fn parse_rec(line: &str) -> Option<Rec> {
    let mut p = P { b: line.as_bytes(), i: 0 };
    p.eat(b'{')?;
    let mut r = Rec {
        ty: String::new(),
        t: 0,
        case: String::new(),
        l: 0,
        mask: None,
        cls: None,
        gst: None,
        cuts: None,
        counts: None,
        wpos: None,
        by: None,
        range: None,
        den: None,
        lden: None,
        lam: None,
        kap: None,
        nu: None,
        x: None,
        a2: None,
        mu2: None,
        sg2: None,
        q: None,
        a1: None,
    };
    // the required fields; any field seen twice gives None (serde_json refuses duplicate fields)
    let mut seen: u32 = 0;
    if p.peek()? == b'}' {
        return None;
    }
    loop {
        let k = p.str()?;
        p.eat(b':')?;
        let bit = match k {
            "type" => {
                r.ty = p.str()?.to_string();
                0
            }
            "t" => {
                r.t = p.int()?;
                1
            }
            "case" => {
                r.case = p.str()?.to_string();
                2
            }
            "L" => {
                r.l = p.int()?;
                3
            }
            _ => {
                // optional fields: null is None
                let isnull = p.null();
                let bit = match k {
                    "mask" => 4,
                    "cls" => 5,
                    "gst" => 6,
                    "cuts" => 7,
                    "counts" => 8,
                    "wpos" => 9,
                    "by" => 10,
                    "range" => 11,
                    "den" => 12,
                    "lden" => 13,
                    "lam" => 14,
                    "kap" => 15,
                    "nu" => 16,
                    "x" => 17,
                    "a2" => 18,
                    "mu2" => 19,
                    "sg2" => 20,
                    "Q" => 21,
                    "A1" => 22,
                    _ => return None,
                };
                if !isnull {
                    match bit {
                        4 => r.mask = Some(p.int()?),
                        5 => {
                            let v = p.pair()?;
                            if !(0..=255).contains(&v[0]) || !(0..=255).contains(&v[1]) {
                                return None;
                            }
                            r.cls = Some([v[0] as u8, v[1] as u8]);
                        }
                        6 => r.gst = Some(p.map(|p| p.str().map(|s| s.to_string()))?),
                        7 => r.cuts = Some(p.arr(|p| p.str().map(|s| s.to_string()))?),
                        8 => r.counts = Some(p.arr(|p| p.int().and_then(|v| u32::try_from(v).ok()))?),
                        9 => r.wpos = Some(p.map(|p| p.int().and_then(|v| u32::try_from(v).ok()))?),
                        10 => {
                            let v = p.arr(|p| p.str().map(|s| s.to_string()))?;
                            if v.len() != 2 {
                                return None;
                            }
                            let mut it = v.into_iter();
                            r.by = Some((it.next()?, it.next()?));
                        }
                        11 => r.range = Some(p.pair()?),
                        12 => r.den = Some(p.int()?),
                        13 => r.lden = Some(p.int()?),
                        14 => r.lam = Some(p.map(|p| p.int())?),
                        15 => r.kap = Some(p.map(|p| p.int())?),
                        16 => r.nu = Some(p.pair()?),
                        17 => r.x = Some(p.arr(|p| p.int())?),
                        18 => r.a2 = Some(p.pair()?),
                        19 => r.mu2 = Some(p.int()?),
                        20 => r.sg2 = Some(p.int()?),
                        21 => r.q = Some(p.arr(|p| p.int())?),
                        22 => r.a1 = Some(p.int()?),
                        _ => return None,
                    }
                }
                bit
            }
        };
        if seen >> bit & 1 == 1 {
            return None;
        }
        seen |= 1 << bit;
        match p.peek()? {
            b',' => p.i += 1,
            b'}' => {
                p.i += 1;
                break;
            }
            _ => return None,
        }
    }
    p.ws();
    if p.i != p.b.len() || seen & 0xF != 0xF {
        return None;
    }
    Some(r)
}
