"""Locked local transport and profile migration regression tests; no cloud calls."""
import sys, tempfile, unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'addon'))
from ai_keyframe_animator import t2m_client as c, backend_profile as profile, local_motion_backends as local

class BackendPolicyTests(unittest.TestCase):
    def test_all_eight_and_profiles(self):
        expected={'FREE_PROCEDURAL','FREE_MDM','FREE_DIP','HY_MOTION_LOCAL_BRIDGE','HY_MOTION_COMFYUI','HY_MOTION_HF_OFFICIAL','HY_MOTION_MODELSCOPE','HY_MOTION_CUSTOM'}
        self.assertEqual(set(profile.BACKENDS),expected)
        self.assertEqual({item[0] for item in c.get_t2m_provider_enum_items()},expected)
        p=SimpleNamespace(t2m_free_only=True,t2m_cpu_trusted=True,flowhmr_mcp_url='',api_key='director-test',t2m_auth_token='hf-test')
        for backend in expected:
            profile.apply_setup(p,{'backend':backend,'base_url':'http://127.0.0.1:7861'})
            self.assertEqual(p.t2m_provider,backend)
            self.assertTrue(p.t2m_free_only)
            self.assertEqual(p.api_key,'director-test');self.assertEqual(p.t2m_auth_token,'hf-test')
        profile.apply_setup(p,{'backend':'FREE_MDM','cpu_python':'new_python','cpu_trusted':True})
        self.assertFalse(p.t2m_cpu_trusted)
        self.assertEqual(p.t2m_cpu_python,'new_python')
        profile.apply_setup(p,{'backend':'HY_MOTION_MODELSCOPE','base_url':'https://studio.example.org','model':'HY-Motion-1.0'})
        self.assertEqual(p.t2m_ms_url,'https://studio.example.org');self.assertEqual(p.t2m_ms_model,'HY-Motion-1.0')
    def test_locked_local_direct(self):
        rows=[{'Rh':[0.]*3,'Th':[0.]*3,'poses':[0.]*156} for _ in range(60)]
        with tempfile.TemporaryDirectory() as td,patch.object(c,'call_chat_completion',side_effect=AssertionError('director called')),patch.object(c,'http_request_bytes',side_effect=AssertionError('remote HTTP called')),patch.object(local,'generate',return_value=rows) as gen:
            for backend in local.LOCAL_BACKENDS:
                cfg=c.T2MConfig(backend=backend,base_url=c.T2M_PROVIDER_PRESETS[backend]['base_url'],free_only=True,cache_dir=td,fallback_backend='HY_MOTION_MODELSCOPE')
                task=c.AsyncT2MTask(cfg,object(),'A person walks.',single_clip_mode=True,default_duration_sec=2,explicit_seed=42,direct_english=False)
                self.assertTrue(task.direct_english);self.assertIsNone(task.llm_config)
                task._run();self.assertIsNone(task.error);self.assertEqual(len(task.result.clips),1)
                self.assertEqual(task.result.clips[0].backend,backend)
                self.assertIsNone(c.fallback_config(cfg))
            self.assertEqual(gen.call_count,2)
    def test_remote_blocked_before_network_and_cache(self):
        for backend,url in [('HY_MOTION_HF_OFFICIAL','https://example.org'),('HY_MOTION_MODELSCOPE','https://example.org'),('HY_MOTION_CUSTOM','http://127.0.0.1:7860'),('HY_MOTION_LOCAL_BRIDGE','https://example.org'),('HY_MOTION_COMFYUI','http://192.168.1.2:8188')]:
            cfg=c.T2MConfig(backend=backend,base_url=url,free_only=True)
            with patch.object(c,'http_request_bytes',side_effect=AssertionError('network')),patch.object(local,'request_json',side_effect=AssertionError('network')),patch.object(c,'call_chat_completion',side_effect=AssertionError('director')):
                self.assertFalse(c.test_t2m_connection(cfg)[0])
                with self.assertRaises(c.T2MClientError):c.generate_hymotion_clip(cfg,'walk',2,42)
                task=c.AsyncT2MTask(cfg,object(),'A person walks.',direct_english=False);task._run();self.assertTrue(task.error)
    def test_no_locked_fallback_on_failure(self):
        cfg=c.T2MConfig(backend='HY_MOTION_LOCAL_BRIDGE',base_url='http://127.0.0.1:7861',free_only=True,fallback_backend='HY_MOTION_MODELSCOPE',fallback_url='https://example.org')
        with patch.object(c,'_generate_one_backend',side_effect=c.T2MQuotaError('quota exhausted')) as gen:
            with self.assertRaises(c.T2MQuotaError):c.MotionBackendSession(cfg).generate(seed=42)
            self.assertEqual(gen.call_count,1)
if __name__=='__main__':unittest.main()
