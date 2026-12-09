"""Blender UI for editable stitch projects and external JSON recipes."""
import json
from pathlib import Path
import bpy
from bpy.props import StringProperty
from bpy_extras.io_utils import ExportHelper, ImportHelper
from .queue_projects import (capture, snapshot, backup_queue, restore, validate,
                             missing_paths, export_json, import_json)

def _props(context):
    return context.scene.ai_keyframe_animator

def _selected(props):
    i=props.stitch_recipe_index
    if 0<=i<len(props.stitch_recipes):
        return props.stitch_recipes[i]
    raise ValueError("请先选中一个已保存的方案")

def _restore_message(context,data,n):
    parts=[f"已恢复 {n} 段动作及所有拼接参数；可继续编辑、追加或重新生成。"]
    absent=missing_paths(data)
    if absent:
        parts.append(f"{len(absent)} 个源文件不在原位置，请修改对应段的素材路径。")
    scene=context.scene
    if ("fps" in data and
        abs(data["fps"]/data.get("fps_base",1.0)-
            scene.render.fps/max(1e-6,scene.render.fps_base))>0.01):
        parts.append(f"原方案帧率 {data['fps']/data.get('fps_base',1.0):.3g} FPS；当前场景帧率未自动修改。")
    return " ".join(parts)

class AI_ANIM_UL_stitch_recipes(bpy.types.UIList):
    def draw_item(self,context,layout,data,item,icon,active_data,active_propname,index):
        row=layout.row(align=True)
        row.label(text=item.name,icon="ACTION" if item.action_name else "FILE_TEXT")
        sub=row.row()
        sub.alignment="RIGHT"
        sub.label(text=f"{item.clip_count} 段")

class AI_ANIM_OT_save_stitch_recipe(bpy.types.Operator):
    bl_idname="ai_anim.save_stitch_recipe"
    bl_label="保存当前方案"
    bl_description="将队列及全部拼接参数作为可重新编辑的版本保存到当前 Blender 工程"
    bl_options={"REGISTER","UNDO"}
    def execute(self,context):
        props=_props(context)
        try:
            item=snapshot(props,context.scene,bpy.path.abspath,force=True)
            if item is None:
                raise ValueError("当前拼接队列为空")
        except Exception as exc:
            self.report({"ERROR"},str(exc))
            return {"CANCELLED"}
        props.stitch_status=f"已保存方案：{item.name}（{item.clip_count} 段）。请保存 .blend 工程。"
        self.report({"INFO"},props.stitch_status)
        return {"FINISHED"}

class AI_ANIM_OT_restore_stitch_recipe(bpy.types.Operator):
    bl_idname="ai_anim.restore_stitch_recipe"
    bl_label="恢复选中方案"
    bl_description="备份当前队列后，恢复所选方案的动作顺序及参数，不立即改动动画"
    bl_options={"REGISTER","UNDO"}
    def execute(self,context):
        props=_props(context)
        try:
            index=props.stitch_recipe_index
            data=validate(json.loads(_selected(props).payload))
            backup_queue(context,"恢复其他方案前")
            n=restore(props,data)
            props.stitch_recipe_index=index
        except Exception as exc:
            self.report({"ERROR"},f"恢复失败：{exc}")
            return {"CANCELLED"}
        props.stitch_status=_restore_message(context,data,n)
        self.report({"INFO"},props.stitch_status)
        return {"FINISHED"}

class AI_ANIM_OT_delete_stitch_recipe(bpy.types.Operator):
    bl_idname="ai_anim.delete_stitch_recipe"
    bl_label="删除选中方案"
    bl_description="仅删除选中的队列存档，不删除源素材、当前队列或成品 Action"
    bl_options={"REGISTER","UNDO"}
    def invoke(self,context,event):
        if not _props(context).stitch_recipes:
            return {"CANCELLED"}
        return context.window_manager.invoke_confirm(self,event)
    def execute(self,context):
        props=_props(context)
        try:
            _selected(props)
            props.stitch_recipes.remove(props.stitch_recipe_index)
            props.stitch_recipe_index=max(0,min(props.stitch_recipe_index,len(props.stitch_recipes)-1))
        except Exception as exc:
            self.report({"ERROR"},str(exc))
            return {"CANCELLED"}
        props.stitch_status="已删除方案存档，未删除对应成品 Action。"
        return {"FINISHED"}

class AI_ANIM_OT_export_stitch_recipe(bpy.types.Operator,ExportHelper):
    bl_idname="ai_anim.export_stitch_recipe"
    bl_label="导出当前拼接方案"
    bl_description="将当前队列和参数保存为独立 JSON 文件，可在其他 Blender 工程重新导入"
    filename_ext=".aistitch.json"
    filter_glob: StringProperty(default="*.aistitch.json;*.json",options={"HIDDEN"})
    def invoke(self,context,event):
        if not _props(context).stitch_clips:
            self.report({"WARNING"},"请先添加动作")
            return {"CANCELLED"}
        if not self.filepath:
            self.filepath=bpy.path.ensure_ext(bpy.path.clean_name(_props(context).stitch_recipe_name or "Motion"),self.filename_ext)
        return ExportHelper.invoke(self,context,event)
    def execute(self,context):
        try:
            props=_props(context)
            path=bpy.path.ensure_ext(self.filepath,self.filename_ext)
            export_json(path,capture(props,context.scene,bpy.path.abspath))
        except Exception as exc:
            self.report({"ERROR"},f"导出失败：{exc}")
            return {"CANCELLED"}
        props.stitch_status=f"已导出 {len(props.stitch_clips)} 段动作的可编辑方案：{path}"
        self.report({"INFO"},props.stitch_status)
        return {"FINISHED"}

class AI_ANIM_OT_import_stitch_recipe(bpy.types.Operator,ImportHelper):
    bl_idname="ai_anim.import_stitch_recipe"
    bl_label="导入拼接方案"
    bl_description="读取独立 JSON 方案，备份旧队列后恢复动作及参数；不自动生成动画"
    bl_options={"REGISTER","UNDO"}
    filename_ext=".aistitch.json"
    filter_glob: StringProperty(default="*.aistitch.json;*.json",options={"HIDDEN"})
    def execute(self,context):
        props=_props(context)
        try:
            data=import_json(self.filepath)
            backup_queue(context,"导入方案前")
            n=restore(props,data)
        except Exception as exc:
            self.report({"ERROR"},f"导入失败，未替换当前队列：{exc}")
            return {"CANCELLED"}
        props.stitch_status=_restore_message(context,data,n)
        try:
            snapshot(props,context.scene,bpy.path.abspath,"导入 "+data["name"])
        except Exception as exc:
            props.stitch_status+=f"（队列已恢复，但内部存档失败：{exc}）"
        self.report({"INFO"},props.stitch_status)
        return {"FINISHED"}
