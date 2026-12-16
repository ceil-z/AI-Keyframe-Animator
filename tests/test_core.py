import importlib, json, math, os, sys, tempfile, threading, unittest, types
from pathlib import Path
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"addon"))
sys.path.insert(0,str(ROOT/"runtime"))
from ai_keyframe_animator import local_motion_backends as backend
from ai_keyframe_animator import t2m_client as t2m
from smpl_format import motion_document
import hymotion_bridge
class CoreTests(unittest.TestCase):
    def test_procedural_aliases(self):
        from ai_keyframe_animator import free_motion as fm
        self.assertEqual(fm.action_for("A person slowly raises both arms.")[0],"raise")
        self.assertEqual(fm.action_for("双手抬起")[0],"raise")
        self.assertEqual(fm.action_for("A person walks forward for two steps.")[0],"walk")
        with self.assertRaises(ValueError):
            fm.action_for("A person does a complex backflip.")
    def test_bridge(self):
        doc=motion_document({"Rh":[[0.,0.,0.],[0.,0.,0.]],"trans":[[0.,0.,0.],[0.,.01,0.]],"poses":[[0.]*156,[0.]*156]})
        class FakeEngine(hymotion_bridge.MotionEngine):
            def weights_present(self):return True
            def run(self,job,*args):
                with self.lock:
                    self.jobs[job]={"status":"done","motion":doc}
                    self.busy=False
        engine=FakeEngine(".","HY-Motion-1.0-Lite","cpu")
        server=ThreadingHTTPServer(("127.0.0.1",0),hymotion_bridge.make_handler(engine))
        thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
        try:
            with tempfile.TemporaryDirectory() as td:
                c=t2m.T2MConfig(base_url=f"http://127.0.0.1:{server.server_port}",backend=backend.BRIDGE,cache_dir=td,timeout=60,auth_token="TEST_ONLY",free_only=True)
                self.assertEqual(t2m.resolve_t2m_token("TEST_ONLY",backend.BRIDGE),"")
                clip=t2m.generate_hymotion_clip(c,"A person walks.",2.,123)
                self.assertEqual(clip.frame_count,2)
                self.assertTrue(t2m.generate_hymotion_clip(c,"A person walks.",2.,123).from_cache)
        finally:server.shutdown();server.server_close();thread.join(timeout=5)
    def test_local_url(self):
        for bad in ("https://example.com","http://192.168.0.1:7861","http://user@127.0.0.1"):
            with self.assertRaises(backend.BackendError):backend.local_url(bad)
    def test_rna_annotations_not_postponed(self):
        import ast
        for p in (ROOT/"addon"/"ai_keyframe_animator").glob("*.py"):
            tree=ast.parse(p.read_text(encoding="utf-8"),feature_version=(3,10))
            deferred=any(isinstance(n,ast.AnnAssign) and isinstance(n.annotation,ast.Call) and isinstance(n.annotation.func,ast.Name) and n.annotation.func.id.endswith("Property") for n in ast.walk(tree))
            if deferred:
                self.assertFalse(any(isinstance(n,ast.ImportFrom) and n.module=="__future__" and any(x.name=="annotations" for x in n.names) for n in tree.body),p.name)
if __name__=="__main__":unittest.main()
