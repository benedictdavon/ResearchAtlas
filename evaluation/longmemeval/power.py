"""Holdout power for paired accuracy comparisons (docs/memory-allocation-phase3.md, section 7).

Simulates paired correct/incorrect outcomes from development-set discordance rates and reports
- superiority power: the share of simulated holdouts in which the exact two-sided McNemar p is below alpha in the
  favoured direction;
- non-inferiority power: the share in which the lower bound of a paired 95% Wald interval for the difference
  exceeds -margin;
- the expected half-width of that interval.

    python -m evaluation.longmemeval.power --left-only 2 --right-only 9 --n 50 --sizes 60 100
"""

import argparse
import json
import math
import random

from .phase2 import mcnemar_exact


def simulate(p_left, p_right, n, margin, alpha=0.05, draws=4000, seed="researchatlas-phase3-power"):
    rng = random.Random(f"{seed}/{p_left}/{p_right}/{n}")
    superior = noninferior = 0
    widths = []
    for _ in range(draws):
        b = c = 0
        for _ in range(n):
            u = rng.random()
            if u < p_left:
                b += 1
            elif u < p_left + p_right:
                c += 1
        diff = (c - b) / n
        var = ((b + c) / n - diff * diff) / n
        half = 1.96 * math.sqrt(max(var, 0.0))
        widths.append(half)
        superior += c > b and mcnemar_exact(b, c) < alpha
        noninferior += diff - half > -margin
    return {
        "n": n,
        "superiority_power": round(superior / draws, 3),
        f"noninferiority_power_margin_{margin}": round(noninferior / draws, 3),
        "median_ci_half_width": round(sorted(widths)[len(widths) // 2], 3),
    }


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--left-only", type=int, required=True, help="dev cases only the reference arm answered")
    ap.add_argument("--right-only", type=int, required=True, help="dev cases only the candidate arm answered")
    ap.add_argument("--n", type=int, required=True, help="dev cases")
    ap.add_argument("--sizes", type=int, nargs="+", default=[60, 100])
    ap.add_argument("--margin", type=float, default=0.10)
    args = ap.parse_args()
    p_left, p_right = args.left_only / args.n, args.right_only / args.n
    print(json.dumps([simulate(p_left, p_right, size, args.margin) for size in args.sizes]))


if __name__ == "__main__":
    main()
