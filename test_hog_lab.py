import unittest
import json
from tools.hog_lab import engine as e


class Lab(unittest.TestCase):
    def test_single_card_launcher_reuses_the_gallery_service(self):
        self.check_launcher('--examples', 8767, 'defense.html?best=all')

    def test_opening_launcher_reuses_the_opening_service(self):
        self.check_launcher('--opening', 8772, 'opening.html')

    def check_launcher(self, option, port, page):
        from unittest.mock import MagicMock, patch
        from tools.hog_lab import serve
        response = MagicMock()
        response.__enter__.return_value.read.return_value = b'hog26-lab'
        with patch('sys.argv', ['serve',option,'--port',str(port)]), \
                patch.object(serve, 'start', side_effect=OSError) as start, \
                patch.object(serve, 'urlopen', return_value=response) as pulse, \
                patch.object(serve.webbrowser, 'open') as show:
            serve.main()
        start.assert_called_once_with(port)
        pulse.assert_called_once_with(f'http://127.0.0.1:{port}/pulse', timeout=1)
        show.assert_called_once_with(f'http://127.0.0.1:{port}/{page}')

    @unittest.skipUnless((e.OUT/'sprites.json').is_file(),'requires the local artwork')
    def test_spawned_units_use_their_own_visible_sprites(self):
        from PIL import Image
        data=json.loads((e.OUT/'sprites.json').read_bytes())
        for name in ('SkeletonTrooper','GoblinHero_Flag_Building','MusketeerTurret',
                     'DarkPrinceHero_Mount','EliteArcherHero_Dummy','TombstoneHero_Monster_Active'):
            with self.subTest(unit=name):
                ref=data['units'].get(str(data['types'].index(name)))
                self.assertTrue(ref,name)
                meta=data['sheets'][str(ref[0])]
                self.assertEqual(ref[1],name)
                with Image.open(e.OUT/'sprites'/f'{ref[0]}.webp') as im:
                    for x,y,w,h,ax,ay in meta['rects']:
                        self.assertGreater(min(w,h),8)
                        self.assertTrue(im.crop((x,y,x+w,y+h)).getbbox())
                    if name=='SkeletonTrooper':
                        self.assertGreater(len(meta['actions']['run9']),1)

    def test_art_resolves_evolution_scale_and_own_team(self):
        if not (e.ART.parent/'decoded_text').exists():
            self.skipTest('requires the local art source')
        from tools.hog_lab import art
        names,_,available=art.sheets()
        self.assertEqual(available[names.index('Skeleton_EV1')][2],40)
        self.assertEqual(available[names.index('HogRider')][1],'hog_rider_red')
        self.assertEqual(available['blue-HogRider'][1],'hog_rider')

    def test_non_visual_pivots_do_not_hide_whole_actor(self):
        if not (e.ART.parent/'decoded_text').exists():
            self.skipTest('requires the local art source')
        from tools.hog_lab import art
        names,_,available=art.sheets()
        with self.subTest():
            for name in ('Firecracker','ElectroDragon'):
                index=names.index(name)
                scene=art.Scene(available[index][0])
                pose=available[index][1]+'_run1_9'
                pose=next(x for x in scene.exports if x.lower()==pose.lower())
                self.assertTrue(scene.patches(pose))

    def test_hand_and_catalog(self):
        self.assertEqual(len(e.VARIANTS),188)
        for hand in e.HANDS:
            self.assertEqual(sorted(hand),list(range(8)))
        self.assertEqual(len(set(e.HANDS)),5)

    def test_cannon_counterfactual(self):
        for seat in [0,1]:
            lab=e.Case("royal-giant","base",8,0,seat)
            for y,loss in [(10,490),(9,0)]:
                result=lab.run([(10,3,8,y),(30,1,8,7)])
                self.assertEqual((result[0],result[2]),(loss,7))
            self.assertEqual(lab.run([(10,3,8,10)])[0],3920)

    def test_wait_is_real_control(self):
        lab=e.Case("goblin-barrel","base",3,1,0)
        self.assertGreater(lab.run([])[0],0)
        self.assertEqual(min(lab.run(p)[0] for p in lab.plans() if len(p)==1 and p[0][1]==7),0)

    def test_cycle_into_musketeer_and_cannon(self):
        for seat in (0,1):
            case=e.Case('royal-giant','base',3,1,seat)
            plays=[(10,4,3,13),(31,1,5,9),(52,3,8,9)]
            self.assertEqual(case.run(plays)[:3],[0,1735,8])
            with self.assertRaises(ValueError):
                case.run([(10,1,5,9)])

    def test_does_not_cut_off_counterpush(self):
        case=e.Case('royal-giant','base',3,0)
        result=case.run([(25,1,3,4)])
        self.assertFalse(e.active(case.state(),0))
        self.assertGreater(result[3],520)

    def test_princess_control_reaches_game_over(self):
        case=e.Case('princess','base',3,0)
        result=case.run([])
        self.assertEqual(result[:5],[12586,0,0,2915,0])
        self.assertTrue(case.state()['game_over'])

    def test_search_finds_cycled_defense_and_fireball_followup(self):
        from tools.hog_lab.search import solve
        for key,hand in [('royal-giant',1),('three-musketeers',3)]:
            result=solve(e.Case(key,'base',3,hand))
            self.assertEqual([s[0] for s in result['r']],[0,0])

    def test_building_compare_keeps_both_hog_lanes(self):
        from tools.hog_lab.search import solve
        report=solve(e.Case('cannon','base',3,4))
        self.assertEqual(report['p'][0][2],14)
        self.assertEqual(report['a'][0][1:3],(0,3))

    def test_follow_up_search_covers_second_lane_and_second_wave(self):
        from tools.hog_lab.search import solve
        from tools.hog_lab import refine
        for key,form,hand,previous in [
            ('goblin-barrel','ev1',1,318), ('mirror','base',1,400),
            ('graveyard','base',1,130), ('three-musketeers','base',0,1308),
        ]:
            with self.subTest(key=key):
                case=e.Case(key,form,3,hand)
                old=solve(case)
                result=refine.improve(case,old)
                self.assertLess(max(s[0] for s in result['r']),previous)
                self.assertEqual(result['w'],old['w'])
                for seat in (0,1):
                    self.assertEqual(e.Case(key,form,3,hand,seat).run(result['p']),result['r'][seat])

    def test_sideways_transfer_still_checks_card_cycle_and_seats(self):
        from tools.hog_lab import refine
        case=e.Case('graveyard','base',8,3)
        neighbour=[[18,1,3,4],[126,3,7,10],[190,5,6,4]]
        plans=list(refine.transfers(case,[(8,neighbour),(8,[[20,2,3,12]])]))
        self.assertNotIn(((20,2,3,12),),plans)
        self.assertIn(tuple(map(tuple,neighbour)),plans)
        self.assertEqual([e.Case('graveyard','base',8,3,seat).run(neighbour)[0]
                          for seat in (0,1)],[0,0])

    def test_split_barrels_cover_both_towers_and_both_seats(self):
        from tools.hog_lab import refine
        from tools.hog_lab.replay import validate
        # These previous answers leaked exactly one hit, sometimes only on the decoy side.
        for key,hand,cost in [('goblin-barrel',0,8),('mirror',0,9),('mirror',3,8),('mirror',4,8)]:
            for lane in (3,14):
                with self.subTest(key=key,hand=hand,lane=lane):
                    case=e.Case(key,'ev1',lane,hand)
                    twin=e.Case(key,'ev1',lane,hand,1)
                    for p in refine.transfers(case,[]):
                        validate(p,hand)
                        if sum(e.COSTS[step[1]] for step in p)>cost:
                            continue
                        pair=[refine.try_plan(g,p) for g in (case,twin)]
                        if all(r and not r[0] and not r[4] for r in pair):
                            break
                    else:
                        self.fail('No legal split defence protected both seats')

    def test_save_elixir_with_a_cheaper_balloon_defence(self):
        from tools.hog_lab import refine
        from tools.hog_lab.search import solve
        case=e.Case('balloon','base',3,0)
        old=solve(case)
        new=refine.improve(case,old,limit=0,neighbours=[])
        self.assertEqual([s[0] for s in new['r']],[0,0])
        self.assertLessEqual(new['r'][0][2],5)
        self.assertEqual(new['w'],old['w'])
        self.assertEqual(new['a'],old['p'])

    def test_isolated_spell_keeps_same_timing_and_does_not_mutate_the_case(self):
        from tools.hog_lab import refine
        for seat in (0,1):
            case=e.Case('fireball','base',3,0,seat)
            original=case.run([])
            self.assertGreater(original[0],253)
            self.assertEqual(refine.spell_only(case),253)
            self.assertEqual(case.run([]),original)
            self.assertIsNone(refine.spell_only(e.Case('graveyard','base',3,0,seat)))

    def test_audit_rejects_a_wrong_spell_reference(self):
        from tools.hog_lab import check
        from tools.hog_lab.search import solve
        row=solve(e.Case('fireball','base',3,0))
        row['spell']=[253,999]
        with self.assertRaisesRegex(ValueError,'spell'):
            check.verify(('fireball:base',[row]))

    def test_search_can_discard_an_occupied_cannon_position(self):
        from tools.hog_lab import refine
        case=e.Case('goblin-barrel','ev1',8,4)
        bad=((20,1,5,4),(40,5,11,5),(89,3,7,4))
        with self.assertRaises(ValueError):
            case.run(bad)
        self.assertIsNone(refine.try_plan(case,bad))
        self.assertEqual(refine.try_plan(case,[(40,7,5,4)])[2],2)

    def test_specials(self):
        for key,form in e.VARIANTS:
            with self.subTest(key=key,form=form):
                case=e.Case(key,form,3,0,0)
                self.assertEqual(case.played_form,form)
                self.assertEqual(case.run([])[2],0)
                if key in ("mirror","clone","graveyard"):
                    self.assertEqual(len(case.red),2)

    def test_compact_recipe(self):
        from tools.hog_lab.search import solve
        case=e.Case('balloon','base',14,0,0)
        report=solve(case)
        self.assertLess(len(json.dumps(report)),900)
        self.assertNotIn("frames",str(report))
        for seat in (0,1):
            other=e.Case('balloon','base',14,0,seat)
            self.assertEqual(other.run(report['p']),report['r'][seat])
            self.assertLessEqual(report['r'][seat][0],report['w'][seat][0])

    def test_live_trace_keeps_the_in_flight_hit_in_both_seats(self):
        from tools.hog_lab.replay import trace
        for seat in [0,1]:
            case=e.Case('royal-giant','base',8,0,seat)
            plan=[(10,3,8,10),(30,1,8,7)]
            run=trace(case,plan)
            frames=run['frames']
            for name in ('king_levels','tower_levels','unit_levels'):
                self.assertEqual(run[name],[16,16])
            self.assertEqual(frames[1]['units'][0][15],16)
            self.assertEqual(frames[274]['hp'][1],4858)
            self.assertEqual(frames[275]['hp'][1],4368)
            self.assertTrue(any(shot[0]==1 and shot[5]==24 for shot in frames[274]['shots']))
            self.assertEqual(run['result'][:3],[490,1735,7])
            self.assertEqual(run['events'][1]['at'],[8.5,10.5])
            self.assertEqual(frames[0]['hand'],[3,1,2,4])
            self.assertIn(5,frames[11]['hand'])

    def test_levels_follow_hog_perspective_and_individual_unit(self):
        from tools.hog_lab.replay import frame, levels
        case=e.Case('giant','base',3,0,1)
        case.b.step([case.cmd(1,0,3,17)],1)
        state=case.state()
        for unit in state['entities']:
            team,slot=unit[1],unit[4]
            unit[21]=17 if slot<0 else (11 if slot==0 else 13)+team
        self.assertEqual(levels(state,1)['king_levels'],[12,11])
        self.assertEqual(levels(state,1)['tower_levels'],[14,13])
        deck={case.ids[key]:i for i,key in enumerate(e.S.ORDER)}
        giant,=frame(state,1,deck)['units']
        self.assertEqual((giant[1],giant[15]),(1,17))

    def test_replay_snaps_and_resolves_mirror_and_ability(self):
        from tools.hog_lab.replay import trace
        move=trace(e.Case('goblin-drill','ev1',8,0),[])['events'][0]
        self.assertEqual(move['tap'],[5,7])
        self.assertEqual(move['at'],[6,7])
        run=trace(e.Case('mirror','ev1',3,0),[])
        self.assertEqual([r['key'] for r in run['events']],['goblin-barrel','mirror'])
        self.assertEqual(run['events'][1]['cost'],4)
        run=trace(e.Case('knight','hero',3,0),[])
        self.assertTrue(any(r['skill'] for r in run['events']))

    def test_try_own_plan_rejects_non_hand_and_bad_cells(self):
        from tools.hog_lab.replay import validate
        for plan in ([[10,0,2,14]],[[10,3,-1,8]],[[10,1,8,7],[15,3,8,9]],[[10,3,3.2,8]]):
            with self.assertRaises(ValueError):
                validate(plan,0)
        validate([[10,4,3,13],[31,1,5,9],[52,3,8,9]],1)

    def test_reopen_tiny_record_without_saving_frames(self):
        from tools.hog_lab.serve import expand
        from tools.hog_lab.search import solve
        card=e.Case('royal-giant','base',8,0)
        doc={'version':'test','rows':{'royal-giant:base':[solve(card)]*15}}
        request=dict(key='royal-giant',form='base',lane=8,hand=0,seat=1,pick='p')
        run=expand(doc,request)
        raw=json.dumps(run['record'])
        self.assertLess(len(raw),750)
        self.assertNotIn('frames',raw)
        reopened=expand(doc,json.loads(raw))
        self.assertEqual(run['frames'],reopened['frames'])
        self.assertEqual(run['result'],reopened['result'])
        with self.assertRaises(ValueError):
            expand(doc,dict(run['record'],version='mismatch'))
        with self.assertRaises(ValueError):
            expand(doc,dict(request,seat=-1))

    def test_custom_plan_gets_both_seats(self):
        from tools.hog_lab.serve import expand
        doc={'version':'test','rows':{'royal-giant:base':[{}]*15}}
        request=dict(key='royal-giant',form='base',lane=8,hand=0,seat=0,pick='custom',
                     plan=[[10,3,8,10],[30,1,8,7]])
        run=expand(doc,request)
        self.assertEqual([s[0] for s in run['pair']],[490,490])
        self.assertEqual(run['events'][1]['tap'],[8,10])

    def test_delay_changes_only_own_timing_and_exports_replayable_instructions(self):
        from tools.hog_lab.serve import expand
        plan=[[12,4,14,5],[40,7,3,4]]
        doc={'version':'test','rows':{'goblin-barrel:ev1':[{'p':plan}]*15}}
        for seat in (0,1):
            request=dict(key='goblin-barrel',form='ev1',lane=3,hand=1,seat=seat,pick='late')
            try:
                run=expand(doc,request)
            except ValueError as exc:
                self.fail(f'Valid delay comparison rejected: {exc}')
            self.assertEqual([v['t'] for v in run['events']],[0,22,50])
            self.assertEqual([r[:3] for r in run['pair']],[[106,0,3],[106,0,3]])
            self.assertEqual(run['record']['plan'],[[22,4,14,5],[50,7,3,4]])
            self.assertEqual(run['record']['pick'],'custom')
            self.assertEqual(expand(doc,run['record'])['frames'],run['frames'])
        self.assertEqual(plan[0][0],12)
        with self.assertRaises(ValueError):
            expand({'version':'test','rows':{'goblin-barrel:ev1':[{'p':[]}]*15}},request)

    def test_delayed_answer_audit_reports_separate_seat_losses(self):
        from tools.hog_lab import check
        case=e.Case('goblin-barrel','ev1',3,0)
        twin=e.Case('goblin-barrel','ev1',3,0,1)
        plan=[[10,4,14,4],[30,1,3,8],[50,5,3,8],[79,2,3,4]]
        pair=[g.run(plan) for g in (case,twin)]
        wait=[g.run([]) for g in (case,twin)]
        row=dict(p=plan,r=pair,a=[],v=wait,w=wait,n=2,before=106)
        _,report=check.verify(('goblin-barrel:ev1',[row]))
        self.assertEqual(report['counts'].get('late_rechecked'),2)
        delayed=[[20,4,14,4],[40,1,3,8],[60,5,3,8],[89,2,3,4]]
        self.assertEqual(report['late'],[[g.run(delayed)[:2] for g in (case,twin)]])

    def test_single_move_timing_keeps_other_commands_fixed_and_checks_both_seats(self):
        from tools.hog_lab import serve
        doc={'version':'test','rows':{'goblin-barrel:ev1':[{}]*15}}
        req=dict(key='goblin-barrel',form='ev1',lane=14,hand=1,seat=1,pick='custom',
                 version='test',plan=[[22,4,3,5],[50,7,14,4]],index=0)
        samples=dict(serve.timing(doc,req))
        self.assertEqual(set(samples),set(range(12,33)))
        self.assertEqual(samples[20],[[0,0],[0,0]])
        self.assertEqual(samples[21],[[106,0],[106,0]])
        self.assertEqual(samples[24],[[0,0],[106,0]])
        self.assertIsNone(samples[31])  # Less than 20 ticks until The Log.
        self.assertEqual(req['plan'],[[22,4,3,5],[50,7,14,4]])
        for bad in (-1,True,2):
            with self.assertRaises(ValueError):
                serve.timing(doc,dict(req,index=bad))

    def test_single_move_timing_returns_only_tower_results_in_memory(self):
        from tools.hog_lab import serve
        doc={'version':'test','rows':{'mirror:ev1':[{}]*15}}
        req=dict(key='mirror',form='ev1',lane=3,hand=0,seat=0,pick='custom',index=3,
                 plan=[[10,3,2,9],[30,5,3,8],[50,4,3,4],[120,6,14,6]])
        result=serve.timing(doc,req)
        self.assertEqual(dict(result)[128],[[0,0],[0,0]])
        self.assertEqual(dict(result)[129],[[234,0],[234,0]])
        self.assertLess(len(json.dumps(result)),1024)

    def test_team_delay_catches_hits_between_clean_endpoints(self):
        from tools.hog_lab import windows
        cases=[e.Case('royal-giant','base',8,0,s) for s in (0,1)]
        plan=[[10,4,8,13],[31,3,8,10]]
        result=windows.sweep(cases,plan)
        self.assertEqual(result,[[0,0]]+[[490,490]]*3+[[0,0]]*7)
        self.assertEqual(plan,[[10,4,8,13],[31,3,8,10]])

    def test_team_delay_excludes_illegal_or_incomplete_instructions(self):
        from tools.hog_lab import windows
        cases=[e.Case('royal-giant','base',8,0,s) for s in (0,1)]
        self.assertEqual(windows.sweep(cases,[[10,0,8,10]]),[None]*11)
        self.assertEqual(windows.sweep(cases,[[480,4,8,10]])[1:],[None]*10)

    def test_barrel_alternative_uses_no_extra_elixir_for_eleven_delays(self):
        from tools.hog_lab import windows
        cases=[e.Case('goblin-barrel','ev1',3,1,s) for s in (0,1)]
        plan=[[12,4,14,5],[40,7,3,4]]
        row=dict(p=plan,r=[c.run(plan) for c in cases])
        result=windows.review(cases,row,[])
        self.assertEqual(result['loss'],[[0,0]]*9+[[106,106]]*2)
        self.assertEqual(result['safe'],[[0,0]]*11)
        self.assertEqual(result['plan'],[[10,4,14,5],[40,7,3,4]])
        for shift in range(11):
            for case in cases:
                outcome=case.run([[t+shift,c,x,y] for t,c,x,y in result['plan']])
                self.assertEqual(outcome[:3],[0,0,3])
        self.assertEqual(plan,[[12,4,14,5],[40,7,3,4]])

    def test_window_index_skips_wait_and_does_not_cross_recipe_versions(self):
        from tools.hog_lab import windows
        from tools.hog_lab.search import dump
        from tempfile import TemporaryDirectory
        from pathlib import Path
        v='goblin-barrel:ev1'
        rows=[dict(p=[]),dict(p=[[12,4,14,5],[40,7,3,4]],r=[[0,0,3],[0,0,3]])]
        checks=windows.group(v,rows)
        self.assertIsNone(checks[0])
        self.assertEqual(checks[1]['loss'][-1],[106,106])
        counts=windows.summary({v:checks})
        self.assertEqual(counts['responses'],1)
        self.assertEqual(counts['recovered'],1)
        with TemporaryDirectory() as d:
            path=Path(d)/'windows.json.gz'
            dump(dict(sha256='a',rows={v:checks}),path)
            self.assertEqual(windows.read_index('b',path),{})
            self.assertEqual(windows.read_index('a',path)[v],checks)

    def test_window_summary_compares_each_seat_to_its_own_start(self):
        from tools.hog_lab import windows
        checks=[dict(loss=[[32,32]]*11),
                dict(loss=[[10,20],[11,19]]+[[10,20]]*9),
                dict(loss=[[0,0]]*10+[[0,100]])]
        counts=windows.summary({'test':checks})
        self.assertEqual(counts['responses'],3)
        self.assertEqual(counts['sensitive'],2)
        self.assertEqual(counts['interior_only'],1)
        self.assertEqual(counts['at_half'],1)

    def test_delay_window_replays_either_line_without_changing_saved_format(self):
        from tools.hog_lab.serve import expand
        row=dict(p=[[12,4,14,5],[40,7,3,4]],
                 window=dict(loss=[[0,0]]*9+[[106,106]]*2,
                             plan=[[10,4,14,5],[40,7,3,4]],safe=[[0,0]]*11))
        doc={'version':'test','rows':{'goblin-barrel:ev1':[row]*15}}
        for seat in (0,1):
            req=dict(key='goblin-barrel',form='ev1',lane=3,hand=1,seat=seat,pick='shift',lag=9)
            orig=expand(doc,req)
            self.assertEqual(orig['result'][:3],[106,0,3])
            alt=expand(doc,dict(req,pick='safe'))
            self.assertEqual(alt['result'][:3],[0,0,3])
            self.assertEqual(alt['record']['plan'],[[19,4,14,5],[49,7,3,4]])
            self.assertEqual(alt['record']['pick'],'custom')
            self.assertNotIn('window',alt['record'])
            self.assertEqual(alt['frames'],expand(doc,alt['record'])['frames'])
        for bad in (True,1.5,-1,11,None):
            with self.assertRaises(ValueError):
                expand(doc,dict(req,lag=bad))
        row['window']['loss'][9]=[0,106]
        with self.assertRaises(RuntimeError):
            expand(doc,req)
        del row['window']
        with self.assertRaises(ValueError):
            expand(doc,req)

    def test_window_search_can_change_both_timing_and_cell_without_spending_more(self):
        from tools.hog_lab import windows
        cases=[e.Case('knight','base',8,0,s) for s in (0,1)]
        plan=[[28,2,3,8]]
        row=dict(p=plan,r=[c.run(plan) for c in cases])
        result=windows.review(cases,row,[])
        self.assertIn('plan',result)
        self.assertEqual(result['safe'],[[0,0]]*11)
        self.assertLessEqual(sum(e.COSTS[c] for t,c,x,y in result['plan']),2)

    def test_delayed_defence_can_borrow_the_next_openings_improved_plan(self):
        from tools.hog_lab import windows
        # The third hand can replace Spirit with Skeletons on the second drill.
        # The first hand has the same answer, but its own search starts with Skeletons.
        rows=[dict(p=[[10,4,3,8],[45,1,3,4]],a=[[53,1,3,4]],r=[[32,0,5]]*2),
              dict(p=[]),
              dict(p=[[41,1,3,4],[107,5,3,7]],a=[[53,1,3,4]],r=[[32,0,5]]*2)]
        first,wait,third=windows.group('goblin-drill:ev1',rows)
        self.assertIsNone(wait)
        self.assertEqual(first['loss'][2],[432,32])
        for item in (first,third):
            self.assertEqual(item.get('safe'),[[32,32]]*11)
            self.assertNotIn('extra',item)
        self.assertEqual(rows[0]['p'],[[10,4,3,8],[45,1,3,4]])

    def test_cycle_into_spirit_avoids_a_premium_on_the_centre_balloon(self):
        from tools.hog_lab import windows
        rows=[dict(p=[]) for _ in range(10)]
        for i in (5,9):
            rows[i]=dict(p=[[12,1,7,11]],a=[[10,3,8,10]],r=[[0,0,4]]*2)
        result=windows.group('balloon:base',rows)
        self.assertEqual(result[5]['loss'][5],[384,384])
        self.assertNotIn('extra',result[5])
        self.assertEqual(result[5]['safe'],[[0,0]]*11)
        self.assertLessEqual(sum(e.COSTS[c] for t,c,x,y in result[5]['plan']),4)
        self.assertEqual(result[5]['paid']['extra'],1)
        self.assertEqual(result[5]['paid']['safe'],[[0,0]]*11)

    def test_keep_paid_counterattack_and_compare_both_seats_at_the_same_delay(self):
        from tools.hog_lab import windows,serve
        row=dict(p=[[12,1,7,11]],r=[[0,0,4]]*2)
        item=dict(loss=[[0,0]]*5+[[384,384]]*6,
                  plan=[[97,3,8,10],[138,5,8,13]],safe=[[0,0]]*11,
                  paid=dict(plan=[[10,1,5,9],[31,5,5,10]],extra=1,safe=[[0,0]]*11))
        row['window']=item
        rows=[dict(p=[])]*5+[row]
        checks=[None]*5+[item]
        v='balloon:base'
        book=dict(version='test',rows={v:rows})
        self.assertEqual(windows.verify_group(v,rows,checks)['runs'],66)
        for seat in (0,1):
            req=dict(key='balloon',form='base',lane=8,hand=0,seat=seat,pick='paid',lag=5)
            run=serve.expand(book,req)
            self.assertEqual(run['record']['plan'],[[15,1,5,9],[36,5,5,10]])
            self.assertEqual(run['result'][:3],[0,1041,5])
            self.assertEqual(run['comparison']['safe'][seat],[0,0,4])
            self.assertEqual(run['comparison']['shift'][seat],[384,1735,4])
            self.assertNotIn('comparison',run['record'])
            self.assertEqual(serve.expand(book,run['record'])['frames'],run['frames'])
            free=serve.expand(book,dict(req,pick='safe'))
            self.assertEqual(free['comparison']['paid'][seat],[0,1041,5])
        item['paid']['safe'][5]=[0,100]
        with self.assertRaisesRegex(ValueError,'塔损'):
            windows.verify_group(v,rows,checks)
        with self.assertRaises(RuntimeError):
            serve.expand(book,req)
        del item['paid']
        with self.assertRaises(ValueError):
            serve.expand(book,req)

    def test_split_mirror_defence_handles_delayed_decoys_without_extra_elixir(self):
        from tools.hog_lab import windows
        plan=[[10,3,2,9],[30,5,3,8],[50,4,3,4],[120,6,14,6]]
        cases=[e.Case('mirror','ev1',3,0,s) for s in (0,1)]
        row=dict(p=plan,r=[g.run(plan) for g in cases])
        check=dict(loss=windows.sweep(cases,plan))
        self.assertEqual(check['loss'][10],[894,894])
        improved,=windows.share_defences('mirror:ev1',[row],[check])
        self.assertEqual(improved.get('safe'),[[0,0]]*11)
        self.assertNotIn('extra',improved)
        self.assertEqual(improved['loss'],check['loss'])
        self.assertEqual(windows.verify_group('mirror:ev1',[row],[improved])['runs'],44)

    def test_window_audit_rejects_wrong_seat_loss_or_higher_cost(self):
        from tools.hog_lab import windows
        v='goblin-barrel:ev1'
        row=dict(p=[[12,4,14,5],[40,7,3,4]],r=[[0,0,3],[0,0,3]])
        item=dict(loss=[[0,0]]*9+[[106,106]]*2,plan=[[10,4,14,5],[40,7,3,4]],
                  safe=[[0,0]]*11)
        def verify():
            return windows.verify_group(v,[dict(p=[]),row],[None,item])
        self.assertEqual(verify()['runs'],44)
        item['loss'][1]=[0,106]
        with self.assertRaisesRegex(ValueError,'塔损'):
            verify()
        item['loss'][1]=[0,0]
        item['plan']=[[10,4,14,5],[40,1,3,4]]
        with self.assertRaisesRegex(ValueError,'费用'):
            verify()

    def test_more_expensive_balloon_answer_is_labelled_separately(self):
        from tools.hog_lab import windows
        cases=[e.Case('balloon','base',8,0,s) for s in (0,1)]
        plan=[[12,1,7,11]]
        row=dict(p=plan,r=[c.run(plan) for c in cases])
        item=windows.review(cases,row,[])
        self.assertEqual(item['loss'][5],[384,384])
        self.assertEqual(item.get('extra'),1)
        self.assertEqual(sum(e.COSTS[c] for t,c,x,y in item['plan']),5)
        self.assertEqual(item['safe'],[[0,0]]*11)
        counts=windows.summary({'balloon:base':[item]})
        self.assertEqual(counts['recovered'],0)
        self.assertEqual(counts['extra_1'],1)
        items=[None]*5+[item]
        rows=[dict(p=[])]*5+[row]
        self.assertEqual(windows.verify_group('balloon:base',rows,items)['runs'],44)
        item['extra']=2
        with self.assertRaisesRegex(ValueError,'费用'):
            windows.verify_group('balloon:base',rows,items)

