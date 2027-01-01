#!/usr/bin/env python3
"""Phase 5 S3 exact x87 80-bit extended float emulation.

Value = (sign, exp15 biased field, 64-bit mantissa with explicit
integer bit). Every op takes EXPLICIT (pc_bits, rounding) params
— census proved the original has no single global control word
(divide_core temporarily PC=11/RC=00, frndint forcing, finit/
fldcw entries); defaults (64-bit, nearest-even) are API
conveniences only, NOT a claimed original global mode. Slice
models in assets_float.py are NOT rewritten; this module serves
runtime consumers. Invalid-operation result = architectural x87
indefinite QNaN (sign=1, exp=all-ones, mantissa 0xC000...0),
UNVERIFIED by slice models (plan Phase 5 S3)."""
import math, struct
from fractions import Fraction

EXP_BIAS = 16383
EXP_MAX = 0x7FFF
EMIN = -16382
MANT_TOP = 0x8000000000000000
INDEFINITE_QNAN_MANT = 0xC000000000000000
ROUNDINGS = ('nearest-even', 'toward-zero', 'toward-+inf', 'toward--inf')
PC_VALUES = (24, 53, 64)


def _check(pc_bits, rounding):
    if pc_bits not in PC_VALUES:
        raise ValueError(f'pc_bits must be one of {PC_VALUES}, got {pc_bits!r}')
    if rounding not in ROUNDINGS:
        raise ValueError(f'rounding must be one of {ROUNDINGS}, got {rounding!r}')


def _floor_log2(fr):
    n, d = fr.numerator, fr.denominator
    e = n.bit_length() - d.bit_length()
    if e >= 0:
        if n < (d << e): e -= 1
    elif (n << (-e)) < d: e -= 1
    return e


def _round_mag(scaled_abs, neg, rounding):
    fl = math.floor(scaled_abs)
    rem = scaled_abs - fl
    if rem == 0:
        return fl
    if rounding == 'toward-zero':
        return fl
    if rounding == 'toward-+inf':
        return fl if neg else fl + 1
    if rounding == 'toward--inf':
        return fl + 1 if neg else fl
    if rem < Fraction(1, 2):
        return fl
    if rem > Fraction(1, 2):
        return fl + 1
    return fl if fl % 2 == 0 else fl + 1


class X87Float80:
    __slots__ = ('sign', 'exp', 'mant')

    def __init__(self, sign=0, exp=0, mant=0):
        self.sign = 1 if sign else 0
        self.exp = exp & 0x7FFF
        self.mant = mant & 0xFFFFFFFFFFFFFFFF

    @classmethod
    def zero(cls, sign=0):
        return cls(sign, 0, 0)

    @classmethod
    def inf(cls, sign=0):
        return cls(sign, EXP_MAX, MANT_TOP)

    @classmethod
    def qnan_indefinite(cls):
        return cls(1, EXP_MAX, INDEFINITE_QNAN_MANT)

    @classmethod
    def from_bytes10(cls, raw):
        if len(raw) != 10:
            raise ValueError(f'x87 value must be 10 bytes, got {len(raw)}')
        mant, se = struct.unpack('<QH', raw)
        return cls(se >> 15, se & 0x7FFF, mant)

    @classmethod
    def from_fraction(cls, fr, pc_bits=64, rounding='nearest-even', sign=None):
        _check(pc_bits, rounding)
        fr = Fraction(fr)
        if fr == 0:
            return cls.zero(0 if sign is None else (1 if sign else 0))
        sgn = (1 if fr < 0 else 0) if sign is None else (1 if sign else 0)
        neg = sgn == 1
        a = abs(fr)
        e = _floor_log2(a)
        e_eff = max(e, EMIN)
        spacing_exp = e_eff - (pc_bits - 1)
        scaled = a * Fraction(2) ** (-spacing_exp)
        m = _round_mag(scaled, neg, rounding)
        if m == 0:
            return cls.zero(sgn)
        if m >> pc_bits:
            m >>= 1
            e_eff += 1
        if e_eff > 16383:
            return cls._overflow(sgn, pc_bits, rounding)
        if e_eff == EMIN and m < (1 << (pc_bits - 1)):
            return cls(sgn, 0, m << (64 - pc_bits))
        return cls(sgn, e_eff + EXP_BIAS, m << (64 - pc_bits))

    @classmethod
    def _overflow(cls, sgn, pc_bits, rounding):
        maxfinite = cls(sgn, EXP_MAX - 1, ((1 << pc_bits) - 1) << (64 - pc_bits))
        if rounding == 'toward-zero':
            return maxfinite
        if rounding == 'toward-+inf':
            return cls.inf(sgn) if not sgn else maxfinite
        if rounding == 'toward--inf':
            return maxfinite if not sgn else cls.inf(sgn)
        return cls.inf(sgn)

    @classmethod
    def from_int(cls, n, pc_bits=64, rounding='nearest-even'):
        return cls.from_fraction(Fraction(n), pc_bits, rounding)

    @classmethod
    def from_int32(cls, n, pc_bits=64, rounding='nearest-even'):
        if not -0x80000000 <= n <= 0x7FFFFFFF: raise ValueError(f'int32 range: {n!r}')
        return cls.from_int(n, pc_bits, rounding)

    @classmethod
    def from_uint32(cls, n, pc_bits=64, rounding='nearest-even'):
        if not 0 <= n <= 0xFFFFFFFF: raise ValueError(f'uint32 range: {n!r}')
        return cls.from_int(n, pc_bits, rounding)

    @classmethod
    def from_int64(cls, n, pc_bits=64, rounding='nearest-even'):
        if not -(1 << 63) <= n <= (1 << 63) - 1: raise ValueError(f'int64 range: {n!r}')
        return cls.from_int(n, pc_bits, rounding)

    @classmethod
    def from_uint64(cls, n, pc_bits=64, rounding='nearest-even'):
        if not 0 <= n <= (1 << 64) - 1: raise ValueError(f'uint64 range: {n!r}')
        return cls.from_int(n, pc_bits, rounding)

    @classmethod
    def from_double(cls, x, pc_bits=64, rounding='nearest-even'):
        _check(pc_bits, rounding)
        if math.isnan(x):
            return cls(1 if math.copysign(1.0, x) < 0 else 0, EXP_MAX, 0xC000000000000000)
        if math.isinf(x):
            return cls.inf(1 if x < 0 else 0)
        sgn = 1 if math.copysign(1.0, x) < 0 else 0
        return cls.from_fraction(Fraction(x), pc_bits, rounding, sign=sgn)

    @property
    def is_zero(self):
        return self.exp == 0 and self.mant == 0

    @property
    def is_inf(self):
        return self.exp == EXP_MAX and self.mant == MANT_TOP

    @property
    def is_nan(self):
        return self.exp == EXP_MAX and (self.mant & 0x7FFFFFFFFFFFFFFF) != 0

    @property
    def is_subnormal(self):
        return self.exp == 0 and self.mant != 0

    @property
    def is_normal(self):
        return 0 < self.exp < EXP_MAX and bool(self.mant & MANT_TOP)

    def to_fraction(self):
        """Exact Fraction for finite values; None for inf/NaN."""
        if self.exp == EXP_MAX:
            return None
        if self.exp == 0:
            val = Fraction(self.mant) * Fraction(2) ** (EMIN - 63) if self.mant else Fraction(0)
        else:
            val = Fraction(self.mant) * Fraction(2) ** (self.exp - EXP_BIAS - 63)
        return -val if self.sign else val

    def to_bytes10(self):
        return struct.pack('<QH', self.mant, (self.sign << 15) | self.exp)

    def to_double(self):
        if self.is_nan:
            return math.copysign(float('nan'), -1.0 if self.sign else 1.0)
        if self.is_inf:
            return math.copysign(float('inf'), -1.0 if self.sign else 1.0)
        try:
            return float(self.to_fraction())
        except OverflowError:
            return math.copysign(float('inf'), -1.0 if self.sign else 1.0)

    def to_int64(self):
        """Truncate toward zero; NaN/inf/out-of-range -> x87 indefinite -2**63."""
        fr = self.to_fraction()
        if fr is None:
            return -(1 << 63)
        v = int(fr)
        if v < -(1 << 63) or v > (1 << 63) - 1:
            return -(1 << 63)
        return v

    def _neg(self):
        return X87Float80(self.sign ^ 1, self.exp, self.mant)

    def __repr__(self):
        return f'X87Float80(sign={self.sign}, exp={self.exp:#x}, mant={self.mant:#018x})'

    def __eq__(self, other):
        c = compare(self, other)
        return c == 0

    def __lt__(self, other):
        return compare(self, other) == -1

    def __hash__(self):
        if self.is_nan:
            return hash(('x87nan', self.sign, self.exp, self.mant))
        if self.is_inf:
            return hash(('x87inf', self.sign))
        return hash(self.to_fraction())


def compare(a, b):
    """-1/0/1, or None if either is NaN."""
    if a.is_nan or b.is_nan:
        return None
    if a.is_inf or b.is_inf:
        if a.is_inf and b.is_inf:
            return 0 if a.sign == b.sign else (1 if a.sign == 0 else -1)
        if a.is_inf:
            return 1 if a.sign == 0 else -1
        return -1 if b.sign == 0 else 1
    fa, fb = a.to_fraction(), b.to_fraction()
    return (fa > fb) - (fa < fb)


def _nan_propagate(a, b):
    src = a if a.is_nan else b
    return X87Float80(src.sign, EXP_MAX, src.mant | 0x4000000000000000)


def add(a, b, pc_bits=64, rounding='nearest-even'):
    _check(pc_bits, rounding)
    if a.is_nan or b.is_nan:
        return _nan_propagate(a, b)
    if a.is_inf or b.is_inf:
        if a.is_inf and b.is_inf:
            return X87Float80.inf(a.sign) if a.sign == b.sign else X87Float80.qnan_indefinite()
        return X87Float80.inf(a.sign if a.is_inf else b.sign)
    if a.is_zero and b.is_zero:
        if a.sign == b.sign:
            return X87Float80.zero(a.sign)
        return X87Float80.zero(1 if rounding == 'toward--inf' else 0)
    if a.is_zero:
        return X87Float80.from_fraction(b.to_fraction(), pc_bits, rounding, sign=b.sign)
    if b.is_zero:
        return X87Float80.from_fraction(a.to_fraction(), pc_bits, rounding, sign=a.sign)
    total = a.to_fraction() + b.to_fraction()
    if total == 0:
        return X87Float80.zero(1 if rounding == 'toward--inf' else 0)
    return X87Float80.from_fraction(total, pc_bits, rounding)


def sub(a, b, pc_bits=64, rounding='nearest-even'):
    return add(a, b._neg(), pc_bits, rounding)


def mul(a, b, pc_bits=64, rounding='nearest-even'):
    _check(pc_bits, rounding)
    if a.is_nan or b.is_nan:
        return _nan_propagate(a, b)
    sgn = a.sign ^ b.sign
    if a.is_inf or b.is_inf:
        other = b if a.is_inf else a
        if other.is_zero:
            return X87Float80.qnan_indefinite()
        return X87Float80.inf(sgn)
    if a.is_zero or b.is_zero:
        return X87Float80.zero(sgn)
    return X87Float80.from_fraction(a.to_fraction() * b.to_fraction(), pc_bits, rounding)


def div(a, b, pc_bits=64, rounding='nearest-even'):
    _check(pc_bits, rounding)
    if a.is_nan or b.is_nan:
        return _nan_propagate(a, b)
    sgn = a.sign ^ b.sign
    if a.is_inf and b.is_inf:
        return X87Float80.qnan_indefinite()
    if a.is_inf:
        return X87Float80.inf(sgn)
    if b.is_inf:
        return X87Float80.zero(sgn)
    if b.is_zero:
        if a.is_zero:
            return X87Float80.qnan_indefinite()
        return X87Float80.inf(sgn)
    if a.is_zero:
        return X87Float80.zero(sgn)
    return X87Float80.from_fraction(a.to_fraction() / b.to_fraction(), pc_bits, rounding)


def sqrt(a, pc_bits=64, rounding='nearest-even'):
    _check(pc_bits, rounding)
    if a.is_nan:
        return _nan_propagate(a, a)
    if a.is_inf:
        return X87Float80.inf(0) if not a.sign else X87Float80.qnan_indefinite()
    if a.is_zero:
        return X87Float80.zero(a.sign)
    if a.sign:
        return X87Float80.qnan_indefinite()
    fr = a.to_fraction()
    ea = _floor_log2(fr)
    e2 = ea // 2
    spacing_exp = e2 - (pc_bits - 1)
    q = fr / Fraction(2) ** (2 * spacing_exp)
    N, D = q.numerator, q.denominator
    m = math.isqrt(N // D)
    while (m + 1) * (m + 1) * D <= N: m += 1
    while m * m * D > N: m -= 1
    lo = N - m * m * D
    if lo == 0:
        chosen = m
    elif rounding == 'toward-zero' or rounding == 'toward--inf':
        chosen = m
    elif rounding == 'toward-+inf':
        chosen = m + 1
    else:
        # nearest: compare q=N/D against midpoint^2 = (m+1/2)^2 exactly:
        # 4N vs (2m+1)^2 * D  (NOT squared-gap comparison)
        lhs = 4 * N
        rhs = (2 * m + 1) * (2 * m + 1) * D
        if lhs < rhs:
            chosen = m
        elif lhs > rhs:
            chosen = m + 1
        else:
            chosen = m if m % 2 == 0 else m + 1
    val = Fraction(chosen) * Fraction(2) ** spacing_exp
    return X87Float80.from_fraction(val, pc_bits, 'nearest-even')
