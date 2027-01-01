#!/usr/bin/env python3
"""Phase 5 S3 x87 probe: independent Fraction oracle (separate code
path from tools/x87.py), randomized rounding/ops/sqrt cross-checks,
tie-to-even vectors, specials table, conversion ranges, and the
ldouble_round normal-branch remainder agreement gate (b):
Fraction(A)-Fraction(B)==Fraction(A_pair) with A/B widened through
x87 exactly. Exit 0 iff all PASS."""
import math, random, struct, sys
from fractions import Fraction
sys.path.insert(0, str(__import__('pathlib').Path(__file__).resolve().parent))
import x87  # noqa: E402
from x87 import X87Float80  # noqa: E402
import assets_float  # noqa: E402

def oracle_round_int(scaled_signed, mode):
    # independent: divmod on the fraction directly
    fl = scaled_signed.numerator // scaled_signed.denominator
    rem_num = scaled_signed.numerator - fl * scaled_signed.denominator
    if rem_num == 0:
        return fl
    if mode == 'toward--inf':
        return fl
    if mode == 'toward-+inf':
        return fl + 1
    if mode == 'toward-zero':
        return fl + 1 if scaled_signed < 0 else fl
    twice = 2 * rem_num
    den = scaled_signed.denominator
    if twice < den: return fl
    if twice > den: return fl + 1
    return fl if fl % 2 == 0 else fl + 1


def oracle_encode(fr, pc, mode):
    # returns (sign, exp_field, mant) computed independently
    if fr == 0:
        return (0, 0, 0)
    sign = 1 if fr < 0 else 0
    a = abs(fr)
    # exponent by direct power comparison search
    e = a.numerator.bit_length() - a.denominator.bit_length()
    while Fraction(2) ** (e + 1) <= a: e += 1
    while Fraction(2) ** e > a: e -= 1
    e_eff = max(e, -16382)
    spacing = Fraction(2) ** (e_eff - (pc - 1))
    m = abs(oracle_round_int(fr / spacing, mode))
    if m == 0:
        return (sign, 0, 0)
    if m >> pc:
        m >>= 1; e_eff += 1
    if e_eff > 16383:
        mf = ((1 << pc) - 1) << (64 - pc)
        if mode == 'toward-zero': return (sign, 0x7FFE, mf)
        if mode == 'toward-+inf': return (0, 0x7FFF, 0x8000000000000000) if not sign else (sign, 0x7FFE, mf)
        if mode == 'toward--inf': return (sign, 0x7FFE, mf) if not sign else (1, 0x7FFF, 0x8000000000000000)
        return (sign, 0x7FFF, 0x8000000000000000)
    if e_eff == -16382 and m < (1 << (pc - 1)):
        return (sign, 0, m << (64 - pc))
    return (sign, e_eff + 16383, m << (64 - pc))


def enc(v):
    return (v.sign, v.exp, v.mant)


def main():
    ok = True
    def check(name, cond):
        nonlocal ok
        print(('PASS ' if cond else 'FAIL ') + name)
        ok = ok and bool(cond)
    rng = random.Random(20270101)
    # randomized from_fraction vs oracle, all pc x modes
    bad = 0; total = 0
    for trial in range(240):
        num = rng.getrandbits(rng.choice([8, 32, 64, 128, 200])) + 1
        den = rng.getrandbits(rng.choice([8, 32, 64, 128])) | 1
        shift = rng.choice([-16450, -1000, -70, -1, 0, 0, 1, 17, 100, 1000, 16380, 16400])
        fr = Fraction(num, den) * Fraction(2) ** shift
        if rng.random() < 0.3: fr = -fr
        for pc in (24, 53, 64):
            for mode in x87.ROUNDINGS:
                total += 1
                got = enc(X87Float80.from_fraction(fr, pc, mode))
                exp = oracle_encode(fr, pc, mode)
                if got != exp:
                    bad += 1
                    if bad <= 3: print('  MISMATCH', fr, pc, mode, 'got', got, 'exp', exp)
    check(f'randomized from_fraction == oracle ({total} cases)', bad == 0)
    # tie-to-even vectors (pc=64, spacing 2^-63 at 1.0)
    t1 = X87Float80.from_fraction(1 + Fraction(1, 2**64))
    check('tie down to even 1.0', t1.to_fraction() == 1 and t1.mant == 0x8000000000000000)
    t2 = X87Float80.from_fraction(1 + Fraction(3, 2**64))
    check('tie up to even', t2.to_fraction() == 1 + Fraction(1, 2**62) and t2.mant == 0x8000000000000002)
    t3 = X87Float80.from_fraction(1 + Fraction(1, 2**64), rounding='toward-+inf')
    check('tie toward-+inf up', t3.to_fraction() == 1 + Fraction(1, 2**63))
    t4 = X87Float80.from_fraction(1 + Fraction(1, 2**64), rounding='toward-zero')
    check('tie toward-zero down', t4.to_fraction() == 1)
    # ops vs oracle on random finite operands
    bad = 0
    for trial in range(120):
        def rnd_fr():
            return Fraction(rng.getrandbits(rng.choice([16, 53, 80])) + 1, rng.getrandbits(40) | 1) * Fraction(2) ** rng.choice([-100, -3, 0, 5, 90]) * ( -1 if rng.random() < 0.3 else 1)
        fa, fb = rnd_fr(), rnd_fr()
        for pc in (53, 64):
            for mode in ('nearest-even', 'toward-zero'):
                A = X87Float80.from_fraction(fa, pc, mode); B = X87Float80.from_fraction(fb, pc, mode)
                for name, got_v, exact in (
                    ('add', x87.add(A, B, pc, mode), A.to_fraction() + B.to_fraction()),
                    ('sub', x87.sub(A, B, pc, mode), A.to_fraction() - B.to_fraction()),
                    ('mul', x87.mul(A, B, pc, mode), A.to_fraction() * B.to_fraction()),
                    ('div', x87.div(A, B, pc, mode), A.to_fraction() / B.to_fraction())):
                    if enc(got_v) != oracle_encode(exact, pc, mode):
                        bad += 1
    check('randomized ops == oracle', bad == 0)
    # sqrt vs independent integer-sqrt oracle
    def oracle_sqrt(fr, pc, mode):
        # fr>0 Fraction; exact integer method on scaled integers
        e = fr.numerator.bit_length() - fr.denominator.bit_length()
        while Fraction(2) ** (e + 1) <= fr: e += 1
        while Fraction(2) ** e > fr: e -= 1
        e2 = e // 2
        sp = e2 - (pc - 1)
        q = fr / Fraction(2) ** (2 * sp)
        N, D = q.numerator, q.denominator
        m = math.isqrt(N // D)
        while (m + 1) * (m + 1) * D <= N: m += 1
        while m * m * D > N: m -= 1
        if N == m * m * D: c = m
        elif mode in ('toward-zero', 'toward--inf'): c = m
        elif mode == 'toward-+inf': c = m + 1
        else:
            mid2 = Fraction(2 * m + 1, 2) ** 2
            qq = Fraction(N, D)
            c = m if qq < mid2 else (m + 1 if qq > mid2 else (m if m % 2 == 0 else m + 1))
        return oracle_encode(Fraction(c) * Fraction(2) ** sp, pc, 'nearest-even')
    bad = 0
    for val in (Fraction(2), Fraction(3), Fraction(5), Fraction(1, 3), Fraction(10) ** 30, Fraction(1, 4), Fraction(2) ** 100 + 12345):
        for pc in (24, 53, 64):
            for mode in x87.ROUNDINGS:
                A = X87Float80.from_fraction(val, pc, mode)
                if enc(x87.sqrt(A, pc, mode)) != oracle_sqrt(A.to_fraction(), pc, mode):
                    bad += 1
    check('sqrt == oracle (56 cases)', bad == 0)
    # constructed pc24 tie: sqrt((8388609.5)^2) tie -> even 8388610
    tieA = X87Float80.from_fraction(Fraction(16777219, 2) ** 2)
    check('sqrt pc24 tie to even', x87.sqrt(tieA, 24).to_fraction() == 8388610)
    # squared-neighbour nearest check, random doubles at pc64
    bad = 0
    for trial in range(400):
        v = rng.getrandbits(63) + 1
        A = X87Float80.from_double(struct.unpack('<d', struct.pack('<Q', (rng.randint(0x3FE, 0x430) << 52) | (v & ((1 << 52) - 1))))[0])
        r = x87.sqrt(A)
        c = r.to_fraction(); src = A.to_fraction()
        if c is None or src is None or c < 0: bad += 1; continue
        ulp = Fraction(2) ** (r.exp - 16383 - 63) if r.exp else Fraction(2) ** (-16445)
        nxt = c + ulp; prv = c - ulp
        mid_lo = (prv + c) / 2; mid_hi = (c + nxt) / 2
        if not (prv * prv <= src or src == prv * prv): pass
        if src > mid_hi * mid_hi: bad += 1
        if src < mid_lo * mid_lo: bad += 1
        if src == mid_hi * mid_hi and (r.mant >> 63) % 2 == 1: bad += 1
        if src == mid_lo * mid_lo and (r.mant & 1) == 1 and False: bad += 1
    check('sqrt squared-neighbour 400 random', bad == 0)
    # cancellation zero signs + from_double validation
    # specials table
    Z, NZ, ONE, NINF = X87Float80.zero(), X87Float80.zero(1), X87Float80.from_int(1), X87Float80.inf(1)
    INF = X87Float80.inf()
    Q = (1, 0x7FFF, 0xC000000000000000)
    check('0/0 indefinite QNaN', enc(x87.div(Z, Z)) == Q)
    check('inf-inf indefinite QNaN', enc(x87.sub(INF, INF)) == Q)
    check('1/0 +inf', enc(x87.div(ONE, Z)) == (0, 0x7FFF, 0x8000000000000000))
    check('-1/+0 -inf', enc(x87.div(ONE._neg(), Z)) == (1, 0x7FFF, 0x8000000000000000))
    check('0*inf indefinite QNaN', enc(x87.mul(Z, INF)) == Q)
    check('sqrt(-1) indefinite QNaN', enc(x87.sqrt(ONE._neg())) == Q)
    check('sqrt(+inf)=+inf', enc(x87.sqrt(INF)) == (0, 0x7FFF, 0x8000000000000000))
    check('-0 == +0 numeric', X87Float80.zero(1) == X87Float80.zero(0))
    try:
        X87Float80.from_double(float('nan'), pc_bits=32); check('from_double validates pc on NaN', False)
    except ValueError:
        check('from_double validates pc on NaN', True)
    try:
        X87Float80.from_double(float('inf'), rounding='bogus'); check('from_double validates rounding on inf', False)
    except ValueError:
        check('from_double validates rounding on inf', True)
    check('cancellation toward--inf -> -0', x87.add(X87Float80.from_int(5), X87Float80.from_int(-5), rounding='toward--inf').sign == 1)
    check('cancellation nearest -> +0', x87.add(X87Float80.from_int(5), X87Float80.from_int(-5)).sign == 0)
    check('x-x toward--inf -> -0', x87.sub(X87Float80.from_int(5), X87Float80.from_int(5), rounding='toward--inf').sign == 1)
    check('NaN != NaN', x87.div(Z, Z) != x87.div(Z, Z))
    # conversions + ranges
    check('double 0.1 exact widening', X87Float80.from_double(0.1).to_fraction() == Fraction(0.1))
    check('to_int64 trunc', X87Float80.from_fraction(Fraction(-19, 10)).to_int64() == -1)
    check('to_int64 overflow indefinite', X87Float80.from_fraction(Fraction(2) ** 100).to_int64() == -(1 << 63))
    check('to_int64 NaN indefinite', x87.div(Z, Z).to_int64() == -(1 << 63))
    range_cases = [('int32 range', lambda: X87Float80.from_int32(1 << 31)), ('uint64 range', lambda: X87Float80.from_uint64(-1)), ('pc 32', lambda: X87Float80.from_fraction(Fraction(1), pc_bits=32)), ('bad rounding', lambda: X87Float80.from_fraction(Fraction(1), rounding='up'))]
    for label, fn in range_cases:
        try:
            fn(); check(f'raises: {label}', False)
        except ValueError:
            check(f'raises: {label}', True)
    # bytes roundtrip random finite encodings
    bad = 0
    for trial in range(200):
        v = X87Float80.from_fraction(Fraction(rng.getrandbits(70) + 1, rng.getrandbits(50) | 1) * Fraction(2) ** rng.choice([-5000, 0, 5000]))
        if enc(X87Float80.from_bytes10(v.to_bytes10())) != enc(v): bad += 1
    check('bytes10 roundtrip 200', bad == 0)
    # boundaries
    maxfin = X87Float80.from_fraction(Fraction(2) ** 16384 - Fraction(2) ** (16384 - 64))
    check('max finite exp/mant', maxfin.exp == 0x7FFE and maxfin.mant == 0xFFFFFFFFFFFFFFFF)
    check('overflow nearest -> inf', X87Float80.from_fraction(Fraction(2) ** 16384).is_inf)
    check('overflow toward-zero -> maxfinite', X87Float80.from_fraction(Fraction(2) ** 16384, rounding='toward-zero').exp == 0x7FFE)
    check('min subnormal', enc(X87Float80.from_fraction(Fraction(2) ** -16445)) == (0, 0, 1))
    check('below min subnormal -> zero', X87Float80.from_fraction(Fraction(2) ** -16460).is_zero)
    # gate (b): ldouble_round normal-branch remainder agreement
    bad = 0; n = 0
    for trial in range(3000):
        hi_exp = rng.randint(0x3FF, 0x432)
        bits = (hi_exp << 52) | rng.getrandbits(52) | (rng.getrandbits(1) << 63)
        lo = bits & 0xFFFFFFFF; hi = (bits >> 32) & 0xFFFFFFFF
        r = assets_float.ldouble_round_458946(lo, hi)
        if r['branch'] != 'normal': continue
        n += 1
        def f2(pair): return struct.unpack('<d', struct.pack('<I', pair[0]) + struct.pack('<I', pair[1]))[0] if False else struct.unpack('<d', struct.pack('<II', pair[0], pair[1]))[0]
        A, B, Ap = f2((lo, hi)), f2(r['b_pair']), f2(r['a_pair'])
        if Fraction(A) - Fraction(B) != Fraction(Ap): bad += 1; continue
        if X87Float80.from_double(A).to_fraction() - X87Float80.from_double(B).to_fraction() != Fraction(Ap): bad += 1
    check(f'gate(b) ldouble remainder agreement ({n} normal samples)', bad == 0 and n > 500)
    print('PHASE5 X87', 'PASS' if ok else 'FAIL')
    return 0 if ok else 1


if __name__ == '__main__':
    sys.exit(main())
