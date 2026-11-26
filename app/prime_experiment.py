"""Deterministic experiment on consecutive prime gaps."""
import json
import math
import sys
from collections import Counter


def evaluate(limit):
    if not 20 <= limit <= 500_000:
        raise ValueError("Expected limit between 20 and 500000")
    sieve = bytearray(b"\x01") * (limit + 1)
    sieve[:2] = b"\x00\x00"
    for p in range(2, math.isqrt(limit) + 1):
        if sieve[p]:
            sieve[p*p:limit + 1:p] = b"\x00" * ((limit - p*p) // p + 1)
    primes = [i for i in range(limit + 1) if sieve[i]]
    pairs = [(a, b, b-a) for a, b in zip(primes, primes[1:])]
    gaps = Counter(g for _, _, g in pairs)
    record_gap = max(gaps)
    return {"limit": limit, "primes": len(primes), "pairs": len(pairs), "max_gap": record_gap,
            "record_pair": next([a, b] for a, b, g in pairs if g == record_gap),
            "odd_gap_pairs": [[a, b] for a, b, g in pairs if g % 2],
            "first_decrease": next([pairs[i-1][0], a, b] for i, (a,b,g) in enumerate(pairs)
                                   if i and pairs[i-1][2] > g),
            "distribution": [{"gap": g, "count": gaps[g]} for g in sorted(gaps)]}


if __name__ == "__main__":
    print(json.dumps(evaluate(int(sys.argv[1]))))

