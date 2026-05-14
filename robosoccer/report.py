"""
RoboCup Soccer Simulation - Report Generator
Reads JSON logs from 5+ matches and prints the technical report table
required for Segundo Corte.

Usage:
    python report.py --logs logs/
"""

import argparse
import json
import os
from pathlib import Path


def load_stats(logs_dir: Path) -> list:
    stats = []
    for f in sorted(logs_dir.glob("*_stats.json")):
        with open(f) as fp:
            stats.append(json.load(fp))
    return stats


def print_report(stats: list):
    if not stats:
        print("No match stats found in logs/")
        return

    print("\n" + "=" * 70)
    print("  INFORME TÉCNICO - RoboCup Soccer Simulation - VortexFC")
    print("=" * 70)
    print(f"{'Match':<12} {'Cycles':>7} {'Poss%':>7} {'Steals':>8} {'Losses':>8} {'Passes':>8}")
    print("-" * 70)

    total_poss = 0
    total_steals = 0
    total_losses = 0
    total_passes = 0
    total_cycles = 0

    for s in stats:
        mid = s.get("match_id", "?")[:10]
        cycles = s.get("total_cycles", 0)
        poss = s.get("possession_pct", 0)
        steals = s.get("successful_steals", 0)
        losses = s.get("ball_losses", 0)
        passes = s.get("successful_passes", 0)

        print(f"{mid:<12} {cycles:>7} {poss:>7.1f}% {steals:>8} {losses:>8} {passes:>8}")

        total_poss += poss
        total_steals += steals
        total_losses += losses
        total_passes += passes
        total_cycles += cycles

    n = len(stats)
    print("-" * 70)
    print(
        f"{'PROMEDIO':<12} {total_cycles // n:>7} "
        f"{total_poss / n:>7.1f}% {total_steals // n:>8} "
        f"{total_losses // n:>8} {total_passes // n:>8}"
    )
    print("=" * 70)
    print(f"\nPartidos registrados: {n}")
    print(f"Posesión promedio   : {total_poss / n:.1f}%")
    print(f"Robos exitosos avg  : {total_steals / n:.1f}")
    print(f"Pérdidas de balón   : {total_losses / n:.1f}")
    print(f"Pases exitosos avg  : {total_passes / n:.1f}")
    print("=" * 70 + "\n")


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--logs", default="logs", help="Directory with *_stats.json files")
    args = p.parse_args()
    stats = load_stats(Path(args.logs))
    print_report(stats)
