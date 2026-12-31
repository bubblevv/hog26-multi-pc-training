import unittest

from hog_engine.defense import waves as w


class Results(unittest.TestCase):
    def test_label_replay_rejects_changed_time_health_and_hidden_commands(self):
        from hog_engine.defense import data, report
        wave = w.singles(('royal-giant','base'),'train')[0]
        item = data.sample(wave, (), 2)
        self.assertEqual(report.label_check(item, 1), 2)
        selected = item['actions'][item['best']][1]
        initial = selected[1]
        for field in (3,8):
            change = list(initial)
            change[field] += 1
            selected[1] = change
            with self.assertRaises(ValueError):
                report.label_check(item,1)
            selected[1] = initial
        item['public'] = item['public']._replace(played=((21,5,3,12),))
        with self.assertRaises(ValueError):
            report.label_check(item,1)

    def test_success_requires_all_three_goals_in_both_seats_of_one_opening(self):
        from hog_engine.defense import report
        ideal = w.Outcome(0,694,5,700,1,694,6000,0,120,420,())
        injured = ideal._replace(healthy=0)
        quiet = ideal._replace(counter=0)
        hit = ideal._replace(loss=1)
        rows = [dict(trained=(ideal,b)) for b in [ideal, injured, quiet, hit]]
        counts = report.objectives(rows, 'trained')
        self.assertEqual(counts,dict(n=4,zero=3,healthy=3,counter=3,all_three=1))

    def test_only_mark_a_push_as_robust_if_it_gains_and_does_not_leak_on_either_side(self):
        from hog_engine.defense import report
        safe = dict(hold=[[0,694],[0,694]], hog=[[0,2055],[0,2055]],safe=True)
        negative = dict(hold=[[0,694],[0,694]], hog=[[0,3000],[0,0]],safe=False)
        leak = dict(hold=[[0,694],[0,694]], hog=[[0,2055],[1,2055]],safe=False)
        rows = [dict(reply=r,supported=True) for r in [safe,negative,leak,None]]
        self.assertEqual(report.intercepts(rows),
                         dict(supported=4,matched=3,both_gain_safely=1,less_or_equal_output=1,leak=1))
        safe['hog'][1][0]=1
        with self.assertRaises(ValueError):
            report.intercepts(rows)

    def test_do_not_silently_reassign_a_tap_to_a_later_reveal(self):
        from hog_engine.defense import report
        wave=w.Wave(11,(3,1,2,4,0,7,6,5),7607,
                    ((0,'royal-giant','base',3,17),(45,'bats','base',14,17)))
        musk = (21,1,5,9)
        planned = (66,3,8,10)
        actual = (66,4,14,13)
        row=dict(wave=wave,plans={'trained':(musk,actual)},
                 turns=[dict(tick=21,plan=[musk,planned]),dict(tick=66,plan=[actual])])
        report.check_commitments(row,2)
        row['plans']['trained']=((21,1,12,9),actual)
        with self.assertRaises(ValueError):
            report.check_commitments(row,2)
