"""Vectorized reset/step. Rows always put the controlled specialist first."""
from contextlib import AbstractContextManager
import ctypes as ct
from functools import lru_cache

import numpy as np

import arena
from . import build

# Three useful locations per lane per card. Coordinates use the simulator's
# 18 x 34 board with the acting side at the bottom. Index 0 means wait.
LEFT = [
    [(1, 15), (3, 15), (3, 10)],  # hog
    [(4, 2), (5, 8), (7, 10)],   # musketeer
    [(2, 15), (7, 11), (6, 3)],  # ice golem
    [(6, 11), (8, 10), (7, 13)], # cannon
    [(7, 3), (7, 11), (3, 10)],  # skeletons
    [(3, 15), (7, 11), (4, 3)],  # ice spirit
    [(3, 27), (6, 22), (3, 11)], # fireball
    [(3, 16), (3, 10), (6, 14)], # log
]
TILES = np.array([row + [(17-x, y) for x, y in row] for row in LEFT], dtype=np.float32)
MOVES = 1 + TILES.size // 2

# Keep in sync with batch.cpp. Each observation belongs to one player. Never
# pass the second player's private fields to the first player's model.
FRAME = np.dtype([
    ("history", "f4", 10), ("hp", "f4", 6), ("elixir", "f4"),
    ("hand", "f4", 8), ("next", "f4", 8), ("lanes", "f4", (2, 8)),
    ("guide", "f4"), ("priority", "f4"), ("mask", "f4", MOVES), ("event", "f4", 4),
    ("done", "f4"), ("outcome", "f4"), ("plays", "f4"), ("spent", "f4"),
    ("counts", "f4", 8)
])


@lru_cache(maxsize=2)
def native(library=build.LIBRARY):
    build.verify(library)
    api = ct.CDLL(str(library))
    if api.frame_bytes() != FRAME.itemsize or api.task_fields() != (4 if library == build.LIBRARY else 16):
        raise RuntimeError("Incompatible observation layout")

    def array(dtype):
        return np.ctypeslib.ndpointer(dtype=dtype, flags=("C_CONTIGUOUS", "ALIGNED"))

    api.create_batch.argtypes = [ct.c_int, ct.c_int, array("u4"), array("f8"), array("f4"), array(FRAME)]
    api.create_batch.restype = ct.c_void_p
    api.destroy_batch.argtypes = [ct.c_void_p]
    api.destroy_batch.restype = None
    api.step_batch.argtypes = [ct.c_void_p, array("i4"), array(FRAME)]
    api.step_batch.restype = ct.c_int
    if library == build.CORRECTED:
        from dec_arena import teacher_data
        api.load_teacher.argtypes = [ct.c_char_p]
        api.trace_log.argtypes = [ct.c_void_p]
        api.trace_log.restype = ct.c_char_p
        api.opening.argtypes = [array("i4"), array("f8")]
        if not api.load_teacher(teacher_data().encode("ascii")):
            raise RuntimeError("Invalid December teacher")
    return api


class BattleBatch(AbstractContextManager):
    """Use as a context manager. Observations remain valid after the next step."""
    library = build.LIBRARY

    def __init__(self, workers=1):
        if not 1 <= workers <= 64:
            raise ValueError("workers must be between 1 and 64")
        self.api = native(self.library)
        self.workers = workers
        self.handle = None

    def reset(self, tasks, guide=arena.ZERO):
        """Each task is (deal seed, learner seat, rival deck, neural rival)."""
        data = np.asarray(tasks)
        if (data.ndim != 2 or data.shape[1] != 4 or not 1 <= len(data) <= 512
                or data.dtype.kind not in "iu" or np.any(data < 0)
                or np.any(data > [2**32-1, 1, len(arena.NAMES)-1, 1])
                or np.any(data[:, 2] * data[:, 3])):
            raise ValueError("Invalid batch of paired battles")
        weights = np.ascontiguousarray(guide, dtype="f8")
        if weights.shape != (56,) or not np.isfinite(weights).all():
            raise ValueError("Invalid guide")
        return self._create(data, weights)

    def _create(self, data, weights):
        fields, size = (4, 56) if self.library == build.LIBRARY else (16, 128)
        if (data.shape != (len(data), fields) or weights.shape != (size,)
                or not np.isfinite(weights).all()):
            raise ValueError("Invalid simulator input layout")
        self.close()
        self._frames = np.empty((len(data), 2), FRAME)
        self.handle = self.api.create_batch(len(data), min(len(data), self.workers),
                                            np.ascontiguousarray(data, dtype="u4"), weights,
                                            TILES, self._frames)
        if not self.handle:
            raise RuntimeError("Could not initialize the native batch")
        return self._frames.copy()

    def step(self, actions):
        """-1 asks the original rule agent to act. Ended rows stay frozen."""
        if not self.handle:
            raise RuntimeError("Call reset before step")
        a = np.asarray(actions)
        if (a.shape != self._frames.shape or a.dtype.kind not in "iu"
                or np.any(a < -1) or np.any(a >= MOVES)):
            raise ValueError("Invalid action tensor")
        a = np.ascontiguousarray(a, dtype="i4")
        mask = np.take_along_axis(self._frames["mask"], a[..., None], axis=2)[..., 0]
        if np.any((a >= 0) & (mask == 0) & (self._frames["done"] == 0)):
            raise ValueError("Illegal card, placement or cooldown")
        if self.api.step_batch(self.handle, a, self._frames):
            self.close()
            raise RuntimeError("Native battle failed")
        return self._frames.copy()

    def close(self):
        if self.handle:
            self.api.destroy_batch(self.handle)
            self.handle = None

    def __exit__(self, *args):
        self.close()


def result_rows(frames):
    """Same 22 columns as the classic runner, for paired statistical reports."""
    if not frames["done"].all():
        raise ValueError("Unfinished match")
    mine = frames[:, 0]
    columns = [mine["outcome"], mine["history"][:, 0]]
    for side in (0, 1):
        player = frames[:, side]
        towers = player["hp"][:, :3]
        columns.extend([(towers > 0).sum(axis=1), player["plays"], player["spent"], towers])
    columns.append(mine["counts"])
    return np.rint(np.column_stack(columns)).astype(int).tolist()


def check(workers):
    """Compare complete results for both seats, all decks and two deals."""
    tasks = [(s, seat, deck) for s in (31, 2602) for deck in range(6) for seat in (0, 1)]
    with arena.Arena(workers) as old:
        expected = arena.groups(old, [arena.ZERO], [(arena.ZERO, tasks)])[0]
    with BattleBatch(workers) as env:
        initial = env.reset([(*task, 0) for task in tasks])
        frames = initial
        while not frames["done"].all():
            actions = np.full(frames.shape, -1, dtype="i4")
            actions[:, 0] = frames["guide"][:, 0]
            frames = env.step(actions)
        if result_rows(frames) != expected:
            raise RuntimeError("Native batch disagrees with hog_cpu")
    print(f"Verified {len(tasks)} games against hog_cpu, including both seats and all 22 columns.")
