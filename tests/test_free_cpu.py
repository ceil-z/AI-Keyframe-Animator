import json, os, sys, tempfile, threading, time, unittest
from pathlib import Path
from unittest.mock import patch
import numpy as np
from scipy.spatial.transform import Rotation
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'addon'))
from ai_keyframe_animator import free_motion as f, mdm_cpu_runner as runner, t2m_client as c

class FreeTests(unittest.TestCase):
    def test_procedural_all_and_cache(self):
        with tempfile.TemporaryDirectory() as td:
            cfg=c.T2MConfig(backend='FREE_PROCEDURAL',free_only=True,cache_dir=td)
            for action,label,_ in f.ACTIONS:
                clip=c.generate_hymotion_clip(cfg,label,2,42)
                self.assertEqual(clip.frame_count,60)
                self.assertEqual(clip.backend,'FREE_PROCEDURAL')
                doc=json.loads(Path(clip.filepath).read_text(encoding="utf-8"))
                self.assertEqual(doc['source_kind'],'procedural')
                self.assertTrue(c._valid_cached_frames(doc['frames']))
                self.assertTrue(c.generate_hymotion_clip(cfg,label,2,42).from_cache)
            with self.assertRaises(c.T2MClientError):c.generate_hymotion_clip(cfg,'飞天托马斯',2,42)
    def test_free_lock_and_director(self):
        with tempfile.TemporaryDirectory() as td, patch.object(c,'call_chat_completion',side_effect=AssertionError('LLM invoked')),patch.object(c,'http_request_bytes',side_effect=AssertionError('HTTP invoked')):
            cloud=c.T2MConfig(backend='HY_MOTION_MODELSCOPE',free_only=True,cache_dir=td)
            self.assertFalse(c.test_t2m_connection(cloud)[0]); self.assertIsNone(c.fallback_config(cloud))
            with self.assertRaises(c.T2MClientError):c.generate_hymotion_clip(cloud,'walk',2,42)
            config=c.T2MConfig(backend='FREE_PROCEDURAL',free_only=True,cache_dir=td)
            task=c.AsyncT2MTask(config,object(),'走路\n转身\n挥手',default_duration_sec=2,direct_english=False)
            task._run();self.assertTrue(task.done);self.assertIsNone(task.error);self.assertEqual(len(task.result.clips),3)
            self.assertIsNone(task.llm_config)
    def test_conversion(self):
        rest=np.array(runner.REST);x=np.stack([Rotation.from_euler('y',i*.1).apply(rest)+[0,1.128,i*.03] for i in range(20)])
        frames=runner.convert_xyz(x)
        self.assertEqual(len(frames),30);self.assertTrue(c._valid_cached_frames(frames))
        self.assertAlmostEqual(frames[0]['Rh'][1],0,places=5)
        self.assertAlmostEqual(frames[-1]['Rh'][1],1.9,places=4)
        with self.assertRaises(ValueError):runner.convert_xyz(np.zeros((5,22,3)))
    def fake_repo(self,td):
        repo=Path(td)/'fake';repo.mkdir()
        for name in ('sample','utils','model'):
            (repo/name).mkdir();(repo/name/'__init__.py').write_text('')
        (repo/'torch.py').write_text('from contextlib import nullcontext\nclass Tensor:pass\nno_grad=nullcontext\ndef set_num_threads(n):pass\ndef device(d):return d\n')
        (repo/'utils/dist_util.py').write_text('def dev():return "cuda"\n')
        (repo/'model/mdm.py').write_text('class MDM:\n def load_and_freeze_clip(self,version):return self\n def float(self):return self\n')
        (repo/'sample/generate.py').write_text('''import sys,os,socket,numpy as np,time
from pathlib import Path
from utils import dist_util
from model.mdm import MDM
def plot_3d_motion():raise AssertionError('video should be bypassed')
def main():
 args=sys.argv
 assert dist_util.dev()=='cpu'
 assert args[args.index('--device')+1]=='-1'
 assert os.environ['HF_HUB_OFFLINE']=='1'
 assert 'TEST_SECRET_TOKEN' not in os.environ
 assert MDM().load_and_freeze_clip('dummy') is not None
 text=args[args.index('--text_prompt')+1]
 if text=='network':socket.getaddrinfo('example.com',443)
 if text=='slow':time.sleep(10)
 ckpt=Path(args[args.index('--model_path')+1])
 assert ('--autoregressive' in args)==('dip' in str(ckpt))
 out=Path(args[args.index('--output_dir')+1]);out.mkdir()
 rest=np.array('''+repr(runner.REST)+''')
 m=np.stack([rest+[0,1.128,i*.01] for i in range(40)]).transpose(1,2,0)[None]
 np.save(out/'results.npy',{'motion':m,'lengths':[40]})
 plot_3d_motion()
''')
        weights=[]
        for engine,steps,ctx in [('mdm',50,0),('dip',10,20)]:
            w=repo/engine;w.mkdir();(w/'model.pt').write_bytes(b'fake')
            (w/'args.json').write_text(json.dumps({'dataset':'humanml','diffusion_steps':steps,'context_len':ctx}));weights.append(w/'model.pt')
        return repo,weights
    def test_worker_mdm_dip(self):
        with tempfile.TemporaryDirectory() as td,patch.dict(os.environ,{'TEST_SECRET_TOKEN':'not-to-be-sent'}):
            repo,(mdm,dip)=self.fake_repo(td)
            for engine in ('FREE_MDM','FREE_DIP'):
                cfg=c.T2MConfig(backend=engine,free_only=True,cpu_python=sys.executable,cpu_repo=str(repo),cpu_mdm_model=str(mdm),cpu_dip_model=str(dip),cpu_trusted=True,cache_dir=str(Path(td)/'cache'),timeout=20)
                self.assertTrue(c.test_t2m_connection(cfg)[0])
                clip=c.generate_hymotion_clip(cfg,'A person walks.',2,42)
                self.assertEqual(clip.frame_count,60);self.assertEqual(clip.backend,engine)
                self.assertTrue(c.generate_hymotion_clip(cfg,'A person walks.',2,42).from_cache)
            with self.assertRaisesRegex(c.T2MClientError,'Offline CPU mode'):c.generate_hymotion_clip(cfg,'network',2,42)
            cancel=threading.Event();threading.Timer(.5,cancel.set).start()
            with self.assertRaisesRegex(c.T2MClientError,'取消'):c.generate_hymotion_clip(cfg,'slow',2,42,cancel_event=cancel)
    def test_model_requires_trust(self):
        cfg=c.T2MConfig(backend='FREE_MDM',free_only=True)
        self.assertFalse(c.test_t2m_connection(cfg)[0])
        with self.assertRaises(c.T2MClientError):c.generate_hymotion_clip(cfg,'walk',2,42)
if __name__=='__main__':unittest.main()
