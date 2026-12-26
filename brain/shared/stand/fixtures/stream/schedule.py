"""The write schedule of the `stream` fixture: which fact lands on the hot node, when, and from which writer.
usage: schedule.py --rate 500 --dur 600 [--writers 4]   prints one line per fact: seq, due (ms after the start), writer, amount, note
No randomness: every value follows from the fact's number j. The note is j * 2654435761 mod 2^128 in hex (a fixed spread, not a secret)."""
import argparse
a = argparse.ArgumentParser(); a.add_argument("--rate", type=int, default=500); a.add_argument("--dur", type=int, default=600); a.add_argument("--writers", type=int, default=4)
a = a.parse_args()
for j in range(a.rate * a.dur):
    print("%d\t%.3f\t%d\t%d\t%032x" % (j, j * 1000.0 / a.rate, j % a.writers, j % 1000, j * 2654435761 % 2**128))
