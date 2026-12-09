"""Motion library quick-remove and recovery operators."""
import bpy
from bpy.props import StringProperty, EnumProperty
from .library_removal import remove_entry, restore_entry

class AI_ANIM_OT_remove_library_clip(bpy.types.Operator):
    bl_idname = "ai_anim.remove_library_clip"
    bl_label = "移除动捕素材"
    bl_description = "移出素材库列表（保留源文件），也可将未被当前工程引用的源文件移入可恢复回收站"

    filepath: StringProperty(default="", options={"HIDDEN"})
    mode: EnumProperty(name="移除方式",items=[
        ("HIDE","仅移出素材库","保留源文件和所有已保存的队列"),
        ("RECYCLE","源文件移入回收站","移动源文件，不永久删除；其他工程可能无法找到它"),
    ],default="HIDE")

    def _resolve(self,context):
        props=context.scene.ai_keyframe_animator
        if not self.filepath:
            i=props.library_active_index
            if not 0 <= i < len(props.library_clips):
                raise ValueError("请选择动捕素材")
            self.filepath=props.library_clips[i].filepath
        return props

    def invoke(self,context,event):
        try:
            self._resolve(context)
        except Exception as exc:
            self.report({"WARNING"},str(exc))
            return {"CANCELLED"}
        self.mode="HIDE"
        return context.window_manager.invoke_props_dialog(self,width=400)

    def draw(self,context):
        layout=self.layout
        from pathlib import Path
        layout.label(text=Path(self.filepath).name,icon="ACTION")
        layout.prop(self,"mode",expand=True)
        if self.mode=="RECYCLE":
            layout.label(text="仅检查当前打开 .blend 内的引用。",icon="ERROR")
            layout.label(text="其他工程或外部 JSON 可能受影响。")
            layout.label(text="可在素材库回收站恢复原文件。")
        else:
            layout.label(text="不会修改原始文件或拼接队列。",icon="INFO")

    def execute(self,context):
        try:
            props=self._resolve(context)
            rec=remove_entry(props,self.filepath,self.mode,bpy.data.scenes,bpy.path.abspath)
            name=rec.name
        except Exception as exc:
            self.report({"WARNING"},str(exc))
            return {"CANCELLED"}
        props.stitch_status=(f"已移入素材回收站：{name}" if self.mode=="RECYCLE" else
                             f"已从素材库移出：{name}（源文件保留）")
        self.report({"INFO"},props.stitch_status)
        return {"FINISHED"}

class AI_ANIM_OT_restore_library_clip(bpy.types.Operator):
    bl_idname="ai_anim.restore_library_clip"
    bl_label="恢复选中素材"
    bl_description="恢复已移除素材；如果曾移动源文件，则恢复到原始位置，不覆盖同名文件"

    def execute(self,context):
        props=context.scene.ai_keyframe_animator
        try:
            name=restore_entry(props,props.library_removed_index)
        except Exception as exc:
            self.report({"WARNING"},str(exc))
            return {"CANCELLED"}
        props.stitch_status=f"已恢复素材：{name}"
        self.report({"INFO"},props.stitch_status)
        return {"FINISHED"}

class AI_ANIM_UL_removed_library_clips(bpy.types.UIList):
    def draw_item(self,context,layout,data,item,icon,active_data,active_propname,index):
        row=layout.row(align=True)
        row.label(text=item.name,icon="TRASH" if item.recycled_path else "HIDE_ON")
        sub=row.row()
        sub.alignment="RIGHT"
        sub.label(text="回收站" if item.recycled_path else "已移出")
