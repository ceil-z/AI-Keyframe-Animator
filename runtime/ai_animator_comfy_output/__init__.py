"""Additional ComfyUI output node for the installed HY-Motion custom nodes."""
import json, importlib
from .smpl_format import motion_document
class AIAnimatorSMPLHOutput:
    @classmethod
    def INPUT_TYPES(cls):return {"required":{"motion_data":("HYMOTION_DATA",)}}
    RETURN_TYPES=()
    FUNCTION="convert"
    CATEGORY="AI Animator"
    OUTPUT_NODE=True
    def convert(self,motion_data):
        # Import the exact converter from the upstream node's package; no guessed rotation convention.
        package=motion_data.__class__.__module__.rsplit(".",1)[0]
        module=importlib.import_module(package+".hymotion.pipeline.body_model")
        out=motion_data.output_dict
        smpl=module.construct_smpl_data_dict(out["rot6d"][0].detach().cpu().clone(),out["transl"][0].detach().cpu().clone())
        doc=motion_document(smpl)
        return {"ui":{"motion_json":[json.dumps(doc,separators=(",",":"),allow_nan=False)]}}
NODE_CLASS_MAPPINGS={"AIAnimatorSMPLHOutput":AIAnimatorSMPLHOutput}
NODE_DISPLAY_NAME_MAPPINGS={"AIAnimatorSMPLHOutput":"AI Animator SMPL-H Output"}
