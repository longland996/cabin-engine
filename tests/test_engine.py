import json, shutil, subprocess, sys, tempfile, unittest
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from engine import config as config_mod
from engine import abc as abc_mod
from engine import axes as axes_mod
from engine import channels as channels_mod
from engine import compute as compute_mod
from engine import ignition as ignition_mod
from engine import progression as progression_mod
from engine import settle as settle_mod
from engine import skeleton as skeleton_mod
from engine.templates import run_template
DEMO=ROOT/'examples/demo'
class CabinTests(unittest.TestCase):
    def setUp(self): config_mod.bind(DEMO)
    def tearDown(self): config_mod.bind(None)
    def test_config_binding(self):
        self.assertEqual(config_mod.protagonist_id(),'CHAR-001')
        self.assertEqual(config_mod.layer_characters(),('CHAR-001',))
        self.assertEqual(config_mod.current()['stimulus_rates']['gentle_contact'],1.0)
    def test_ignition_probability_and_roll(self):
        self.assertEqual(ignition_mod.ignition_probability(0),0.2)
        self.assertEqual(ignition_mod.ignition_probability(100),0.5)
        self.assertEqual(ignition_mod.ignition_roll('D1-T1','POOL-001'),ignition_mod.ignition_roll('D1-T1','POOL-001'))
        self.assertTrue(0 <= ignition_mod.ignition_roll('D1-T1','POOL-001') < 1)
    def test_abc_coordinate_booking_shame(self):
        table,sha=abc_mod.load_table(DEMO); self.assertTrue(sha)
        self.assertEqual(abc_mod.compute_a(['CHAR-001','CHAR-002'],0,'locked',['CHAR-002']),('A1',0))
        self.assertEqual(abc_mod.compute_a(['CHAR-001','CHAR-002'],11,'open',[])[0],'A3')
        self.assertEqual(abc_mod.booking_tiers(table,{'CHAR-002':[{'a':'A1','b':3,'c':1}]},{'CHAR-002'}),{'CHAR-002':['coerced_complete']})
        self.assertEqual(abc_mod.shame_act_for(table,{'a':'A1','b':2,'c':1}),'contact_clothed')
    def test_axes_ceilings_stage_wake(self):
        s,_=axes_mod.load_axis_s_table(DEMO); z,_=axes_mod.load_axis_z_table(DEMO)
        self.assertEqual(axes_mod.axis_s_max(s),2); self.assertEqual(axes_mod.axis_z_max(z),2)
        axes_mod.check_s_ceiling(s,'CHAR-002',1,0,0,{'A1':{'b_ceiling':1}})
        with self.assertRaises(Exception): axes_mod.check_s_ceiling(s,'CHAR-002',2,1,0,{'A1':{'b_ceiling':1}})
        self.assertEqual(axes_mod.wake_roll('D1-T1',1,1,0.0)['woke'],False)
    def test_channels_opaque(self):
        self.assertFalse(channels_mod.track_developed(2)); self.assertTrue(channels_mod.track_developed(3))
        self.assertEqual(channels_mod.body_bands({'pleasure':0,'shame':0,'fatigue':0},3)['track_development_state'],'developed')
    def test_compute_shame_and_phenomena(self):
        self.assertEqual(compute_mod.shame_beat_delta(['contact_direct'],'private',False),4)
        self.assertEqual(compute_mod.sleep_phenomenon(10,0,0),{'family':'guarding','items':['guarded']})
        facts=[{'id':'s1','type':'stimulus','subject':'CHAR-001','channels':[{'stimulus':'gentle_contact','channel':'channel_a'}],'offset_min':0,'duration_min':10,'asleep':False,'participants':['CHAR-001','CHAR-002']}]
        chars={'CHAR-001':{'id':'CHAR-001','params':{'baselines':{'libido':40,'shame':30,'sleepiness':40,'alertness':50},'sensitivity':{'channel_a':1.0},'cycle':'none'}}}
        personal={'CHAR-001':{'current':{'libido':40,'shame':30,'fatigue':0,'sleepiness':40,'alertness':50,'tension':0,'pleasure':0}}}
        result=compute_mod.compute_sequence(facts,chars,personal,[],shame_events=[{'id':'h1','subject':'CHAR-001','actor':'CHAR-002','grain':1,'acts':['contact_clothed'],'scene':'private','perceived':True}],pairs_state={'insiders':[]})
        self.assertTrue(result['passed']); self.assertEqual(result['shame']['CHAR-001']['current'],32)
    def test_settle_exposure_peak(self):
        fact={'id':'e1','type':'exposure','subject':'CHAR-001','site':'site_a','witnesses':['CHAR-003'],'participants':['CHAR-001','CHAR-003']}
        chosen=settle_mod.select_shame([fact],[]); self.assertEqual(chosen[2],5)
        self.assertIsNone(settle_mod.peak_booking('form_a'))
    def test_progression_scene_track_ratchet(self):
        self.assertEqual(progression_mod.classify_scene({'activity':'work','basis':{'seed_pools':['POOL-001']}}),'work')
        store=progression_mod.apply_segment(progression_mod.empty_store(),segment_id='D1-T1',scene_class='work',date='2026-01-01',shame_events=[{'subject':'CHAR-001','actor':'CHAR-002','acts':['contact_direct']}],stimulus_facts=[{'type':'stimulus','subject':'CHAR-001','channels':[{'stimulus':'warm_contact','channel':'channel_b'}],'duration_min':30,'participants':['CHAR-001','CHAR-002']}],landed_coordinates={'CHAR-002':[{'a':'A1','b':2,'c':1}]})
        self.assertEqual(store['coordinates']['CHAR-002']['A1'],{'b':2,'c':1})
        self.assertEqual(store['development_track']['CHAR-001']['units'],1.0)
        again=progression_mod.apply_segment(store,segment_id='D1-T1',scene_class='work',date='2026-01-01')
        self.assertEqual(again,store)
    def test_skeleton_words_render(self):
        sk={'grains':[{'time':'morning','protagonist':'waiting','actors':[{'who':'Demo Colleague','known':True,'acts':['waited']}],'protagonist_reaction':['calm']}]}
        current={'segment_id':'D1-T1','participants':['CHAR-001','CHAR-002']}
        beats=[{'grain':1,'presence':{'present':['CHAR-001','CHAR-002']},'landed':[{'b':1}]}]
        self.assertEqual(skeleton_mod.validate_skeleton(sk,current,beats,{'CHAR-002':'Demo Colleague'},required=True),sk)
        self.assertIn('Demo Colleague',skeleton_mod.render_skeleton(sk))
    def test_templates_vocabularies(self):
        payload,_,_=run_template('stimulus',datadir=str(DEMO))
        self.assertIn('gentle_contact',payload['vocabularies']['stimulus_kinds'])
        self.assertIn('channel_a',payload['vocabularies'].get('channels',[]) or json.dumps(payload))
        self.assertTrue(any('opaque' in n for n in payload['notes']))
    def test_demo_cli_status_verify_copy(self):
        with tempfile.TemporaryDirectory() as td:
            dest=Path(td)/'demo'; shutil.copytree(DEMO,dest)
            for args in (['status',str(dest)],['verify',str(dest)],['abc','show',str(dest)]):
                out=subprocess.run([sys.executable,'engine.py']+args,cwd=ROOT,text=True,capture_output=True,check=True)
                self.assertTrue(json.loads(out.stdout)['ok'])
if __name__=='__main__': unittest.main()
