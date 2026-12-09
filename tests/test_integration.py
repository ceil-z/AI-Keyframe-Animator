"""Regression coverage for features merged into the public distribution.
Mocked HTTP/SSE data only; does not require an account, GPU, or Blender.
"""
import json, sys, tempfile, threading, unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'addon'))
from ai_keyframe_animator import t2m_client as t2m, modelscope_motion as ms, queue_projects as qp, library_removal as lr
class Collection(list):
    def add(self):
        item=SimpleNamespace(name="",action_name="",bake_pending=False);self.append(item);return item
    def remove(self,index):del self[index]
class IntegrationTests(unittest.TestCase):
    def test_modelscope_http_and_cache(self):
        requests=[];key='local-test-key-not-a-real-credential';model='HY-Motion-1.0-Lite'
        doc={'format':'hymotion_smplh_v1','fps':30,'frames':[{'Rh':[0.]*3,'Th':[0.]*3,'poses':[0.]*156} for _ in range(2)]}
        class Handler(BaseHTTPRequestHandler):
            def log_message(self,*args):pass
            def send(self,body,typ):
                self.send_response(200);self.send_header('Content-Type',typ);self.send_header('Content-Length',str(len(body)));self.end_headers();self.wfile.write(body)
            def do_POST(self):
                data=json.loads(self.rfile.read(int(self.headers['Content-Length'])))['data'];requests.append((self.path,data,self.headers.get('Authorization')))
                self.send(json.dumps({'event_id':'local_job'}).encode(),'application/json')
            def do_GET(self):
                result={'protocol':ms.PROTOCOL,'ok':True,'model':model,'weights_present':True,'motion':doc}
                self.send(('event: complete\ndata: '+json.dumps([result])+'\n\n').encode(),'text/event-stream')
        server=ThreadingHTTPServer(('127.0.0.1',0),Handler);thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
        try:
            with tempfile.TemporaryDirectory() as td:
                config=t2m.T2MConfig(backend=ms.BACKEND,base_url=f'http://127.0.0.1:{server.server_port}',auth_token=key,local_model=model,cache_dir=td,proxy_url='DIRECT')
                self.assertIn('通过',ms.status(config));clip=t2m.generate_hymotion_clip(config,'A person stands.',2,42)
                self.assertEqual(clip.frame_count,2);self.assertTrue(t2m.generate_hymotion_clip(config,'A person stands.',2,42,title='new name').from_cache)
                self.assertEqual(len(requests),2)
                self.assertTrue(all(r[1][0]==key and r[2] is None for r in requests))
                self.assertIn('ai_motion_generate',requests[1][0]);self.assertEqual(requests[1][1][1],model)
        finally:server.shutdown();server.server_close();thread.join(timeout=5)
    def test_quota_fallback_and_credential_separation(self):
        cfg=t2m.T2MConfig(backend='HY_MOTION_HF_OFFICIAL',base_url=t2m.T2M_PROVIDER_PRESETS['HY_MOTION_HF_OFFICIAL']['base_url'],auth_token='mock-hf-key',fallback_backend=ms.BACKEND,fallback_url='https://studio.example.org',fallback_auth_token='mock-dedicated-key-for-local-tests',fallback_model='HY-Motion-1.0-Lite')
        seen=[]
        def generate(c,**kwargs):
            seen.append(c)
            if c.backend=='HY_MOTION_HF_OFFICIAL':raise t2m.T2MQuotaError('quota exhausted')
            return kwargs['seed']
        with patch.object(t2m,'_generate_one_backend',side_effect=generate):
            session=t2m.MotionBackendSession(cfg);self.assertEqual(session.generate(seed=42),42);self.assertEqual(session.generate(seed=43),43)
        self.assertEqual([c.backend for c in seen],['HY_MOTION_HF_OFFICIAL',ms.BACKEND,ms.BACKEND]);self.assertEqual(seen[1].auth_token,cfg.fallback_auth_token);self.assertNotEqual(seen[1].auth_token,cfg.auth_token)
        with patch.object(t2m,'_generate_one_backend',side_effect=t2m.T2MClientError('network failed')) as call:
            with self.assertRaises(t2m.T2MClientError):t2m.MotionBackendSession(cfg).generate(seed=42)
            self.assertEqual(call.call_count,1)
    def test_modelscope_url_policy(self):
        for url in ('https://modelscope.cn/studios/a/b','http://example.org','https://user@studio.example.org','https://a.hf.space','https://studio.example.org/?key=x'):
            with self.assertRaises(ms.StudioError):ms.studio_url(url)
    def test_long_recipe_and_archive(self):
        props=SimpleNamespace(stitch_recipe_name='film',stitch_clips=Collection(),stitch_recipes=Collection(),stitch_active_index=999,stitch_recipe_index=0)
        for k,(default,*_) in qp.SETTINGS.items():setattr(props,k,default)
        for i in range(1000):props.stitch_clips.append(SimpleNamespace(**{**qp.DEFAULTS,'name':f'clip {i}','filepath':f'clip-{i}.fbx'}))
        scene=SimpleNamespace(render=SimpleNamespace(fps=30,fps_base=1.0))
        with tempfile.TemporaryDirectory() as td:
            path=Path(td)/'film.aistitch.json';qp.export_json(path,qp.capture(props,scene));doc=qp.import_json(path);self.assertEqual(len(doc['clips']),1000);self.assertEqual(doc['active_index'],999)
        i=qp.begin_bake_archive(props,scene,str);self.assertEqual(qp.begin_bake_archive(props,scene,str),i);self.assertEqual(len(props.stitch_recipes),1)
        qp.finish_bake_archive(props,i,'finished action');self.assertEqual(len(props.stitch_recipes),1);self.assertFalse(props.stitch_recipes[0].bake_pending)
        j=qp.begin_bake_archive(props,scene,str);self.assertEqual(j,1);self.assertEqual(props.stitch_recipes[0].action_name,'finished action')
    def test_library_recoverable_removal(self):
        with tempfile.TemporaryDirectory() as td:
            src=Path(td)/'clip.fbx';src.write_bytes(b'mock-motion');removed=lr.move_to_recycle(src)
            self.assertFalse(src.exists());self.assertTrue(Path(removed).is_file());lr.restore_file(str(src),removed);self.assertEqual(src.read_bytes(),b'mock-motion')
if __name__=='__main__':unittest.main()
