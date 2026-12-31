"""Offline checks against measured spawned units and the third cannon play."""
import os
import subprocess
import unittest
from build_dec import BUILD as LIB

PROBE = LIB / ("dec_probe.exe" if os.name=="nt" else "dec_probe")


@unittest.skipUnless(PROBE.exists(), "build the December measurement executable first")
class RuleTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        data = subprocess.check_output([PROBE], text=True)
        cls.units, cls.hits, cls.void = [], {}, {}
        for line in data.splitlines():
            label, *values = line.split()
            nums = tuple(map(int,values))
            if label == "unit":
                cls.units.append(nums)
            elif label == "rules":
                cls.rules = nums
            elif label == "void":
                cls.void[nums[0]] = nums[1]
            else:
                cls.hits[nums[:3]] = nums[3]

    def test_ordinary_cannon_never_fires_burst_and_evolved_hits_once_after_delay(self):
        for seat in (0,1):
            for deployment in (1,2,3):
                for tick in range(1,10):
                    expected = 202 if deployment==3 and tick>=8 else 0
                    self.assertEqual(self.hits[seat,deployment,tick],expected,(seat,deployment,tick))

    def test_december_hp_damage_and_interval_for_both_forms_and_rider(self):
        self.assertCountEqual(self.units, [
            (13,3891,867,18),(148,3891,867,18),(36,1280,186,24),(157,1280,186,24),
            (53,870,194,11),(116,1799,184,9),(117,2298,222,16),(120,698,110,12),
            (87,1861,250,17),(87,1861,104,10)])

    def test_resource_phases_and_costs(self):
        self.assertEqual(self.rules, (6,6,2,3,5,5))

    def test_void_damage_is_per_wave_not_all_at_once(self):
        self.assertEqual(self.void, {1:2088,2:1005,4:1005,5:504})
