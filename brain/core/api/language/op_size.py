"""The bounds of an operation tree: its size, its depth and the longest value."""



NODES, DEPTH = 64, 8
INT_TOP = 2 ** 53                       # whole numbers, as the multiplied value: every result at most 2^53 either way
NOW_TOP = 366 * 86400                   # now_plus: at most 366 days either way (now_time's own bound)
UNIQUE_WORK = 100000                    # unique: at most this many element visits (nested ones too) over a whole evaluation
STR_TOP, LIST_TOP = 65536, 10000        # the cost guard on values (always on, as NODES): a text an op reads or makes is at most STR_TOP
                                        # characters, a list at most LIST_TOP items; concat, join, replace and split are measured BEFORE
                                        # they build, so no tree can grow a value past these, however it nests
DEC_DIGITS, DEC_SCALE = 38, 18           # an exact decimal: at most 38 digits in all and 18 after the point (SQL's numeric(38, 18) reads it)
TIME_TOP = 32503680000                  # time_of: whole Unix seconds before the year 3000 (epoch_ms's bound)
N: int = NODES - 1                      # the most args an op can hold
ABSENT = (False, None)


class No(Exception):
    pass


class BudgetSpent(Exception):
    """the evaluation's work or cost budget ran out: never caught by an op, only by run(), so the whole tree is
    absent and no case, is_null, filter, coalesce or and/or can turn a spent budget into an answer"""


TEXT_UNIT = 256                                  # characters of a text that cost one unit of work
