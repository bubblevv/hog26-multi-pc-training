"""Public compatibility API for offline 720 x 1280 BGR observations."""
from functools import cached_property
from field_common import FIELD, gray, load, multi_hits
from field_hand import COSTS, Card, Cards, Mana, elixir_pixels
from field_board import Board, Vision as BoardVision
from field_units import AIR, BUILDING, GROUND, HOG26_UNITS, Unit, UnitDetector


class Vision(BoardVision):
    def __init__(self, root=FIELD, *, detector=None, rosters=None):
        super().__init__(root, detector=detector, rosters=rosters)
        self.root = root

    @cached_property
    def cards(self):
        return Cards(self.root)
