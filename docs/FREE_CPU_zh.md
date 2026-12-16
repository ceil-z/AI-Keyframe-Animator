# 4.4.0 Free CPU Preview：完全本地文字动作

**4.4.0：精简与稳定性修复版。** 通用道具交互模块已移除，插件聚焦人物动作；本版修复局部精修、拼接/多人同场和程序化文字动作问题。 新用户默认程序化 CPU，并开启文字动作免费锁定。八种后端全部保留；锁定允许程序化、MDM、DiP、本机 HY-Motion 桥接及 ComfyUI（仅 HTTP loopback），强制英文直出（程序化支持中文），禁用导演 API 和远程备用。云端/自定义服务须用户手动解锁；应用安装配置不自动解锁。独立服务内部是否访问云端仍由用户负责。MDM/DiP 和所有本地神经模型均需单独准备依赖与权重，真实推理仍待验证。
## 先试无模型模式（不需要 Python、独显、账号、Token 或互联网）

1. 备份 `.blend` 工程及动作素材库，关闭旧版正在执行的任务。Blender 4.2+ 使用 `ai_keyframe_animator-4.4.0-blender42plus.zip` 从磁盘安装；3.6–4.1 使用 legacy ZIP（实验支持）。不要安装外层发布总包。
2. 在「AI 动画 → 2. 文字生成动作」勾选「零云端费用锁定（文字动作）」并选择「程序化 CPU（完全本地）」。升级后可能保留原后端选择，锁定会阻止该面板继续调用原云服务。
3. 「保存库」指向现有动作库。单段模式输入 `走路`，时长 2 秒。先取消「生成后自动拼接」，点击生成，检查动作库和队列。之后选中兼容角色骨架，再手动拼接。
4. 长动作模式输入每行一个动作，例如：

```
走路
转身
后退
挥手
```

可选基本动作：走路、跑步、后退、左转、右转、转身、双手抬起、挥手、下蹲、跳跃、鞠躬、站立；对应英文关键词也可使用。这里是规则模板，不是神经网络或真实视频动捕；不理解复杂语义、次数、情绪、人物互动、街舞或精确物体接触，不能保证步态无滑动。原拼接锁脚、根骨连续等处理仍可使用。CFG 对模板无效。

## MDM / DiP：本机真实模型接入（实验性）

MDM（50 步）和 DiP（10 步）是同一个官方开源项目。源码和权重请仅从官方来源获取；本包没有捆绑这些权重、人体模型、数据集或 Python 环境。官方代码 MIT；数据集、人体模型和权重还需分别遵守许可，尤其是公开或商业使用。PyTorch `.pt` checkpoint 可包含 pickle 对象，只加载自己确认可信的文件。本插件的转换结果采用现有 30fps SMPL-H 兼容格式，源是 HumanML3D 22 关节位置，轴向旋转/手指不可唯一恢复，不能等同原生 SMPL-H。

- 官方项目：https://github.com/GuyTevet/motion-diffusion-model
- MDM 50 步 BERT 版：https://drive.google.com/file/d/1z5IW5Qa9u9UdkckKylkcSXCwIYgLPhIC/view?usp=sharing
- MDM 50 步 CLIP 版：https://drive.google.com/file/d/1cfadR1eZ116TIdXK7qDX1RugAerEiJXr/view?usp=sharing
- DiP 官方说明：https://github.com/GuyTevet/motion-diffusion-model/blob/main/DiP.md
- DiP 权重：https://huggingface.co/guytevet/CLoSD/tree/main/checkpoints/dip/DiP_no-target_10steps_context20_predict40 （下载 `args.json` 与 `model000600343.pt`，不需要优化器权重）
- 数据集项目：https://github.com/EricGuo5513/HumanML3D

### 1. 准备独立 CPU Python 环境

上游官方环境文件是旧版 Ubuntu/CUDA 配置，不应原样在 Windows 核显电脑安装。下面为 Python 3.10 + CPU PyTorch 2.5.1 的候选适配步骤，**未在真实模型环境验证**。建议先 MDM，不要一次下载多个权重。建议至少 16GB 内存、预留数 GB 至数十 GB 的磁盘（实际用量取决于模型/数据集）；不是实测最低硬件要求。普通个人电脑本地推理没有云端 GPU 费用，但可能很慢。

安装 Python 3.10 和 Git 后，在 Windows PowerShell 打开本机目录，执行（无需管理员权限，需联网下载公开代码与依赖）：

```powershell
mkdir D:\AI_Motion_CPU
cd D:\AI_Motion_CPU
git clone https://github.com/GuyTevet/motion-diffusion-model.git
py -3.10 -m venv .venv
$py = "$PWD\.venv\Scripts\python.exe"
& $py -m pip install --upgrade pip wheel "setuptools<70"
& $py -m pip install torch==2.5.1 torchvision==0.20.1 --index-url https://download.pytorch.org/whl/cpu
& $py -m pip install numpy==1.23.5 scipy==1.10.1 matplotlib==3.7.5 moviepy==1.0.3 imageio-ffmpeg transformers==4.45.2 spacy==3.7.5 smplx==0.1.28 h5py tqdm scikit-learn trimesh gdown wandb ftfy regex
& $py -m pip install --no-build-isolation chumpy==0.70
& $py -m pip install git+https://github.com/openai/CLIP.git
& $py -m spacy download en_core_web_sm
& $py -m pip check
& $py -c "import torch,numpy,scipy; print(torch.__version__, torch.cuda.is_available())"
```

如果路径没有 D 盘改为自己的路径。macOS/Linux 使用 `python3.10 -m venv .venv`，解释器为 `.venv/bin/python`；macOS 的 PyTorch 安装命令用默认 PyPI（不使用 Linux/Windows CPU wheel index）。若安装报错，先停在该步骤查看日志，不要换付费服务。不承诺上述依赖组合可覆盖所有平台；官方源码可能变化，建议记录 `git rev-parse HEAD`。

### 2. 准备官方资源

进入 `motion-diffusion-model`，按官方 README 的 text-to-motion 下载脚本准备 SMPL、GloVe、评估资源等（Windows 可通过 Git Bash 执行 `prepare/*.sh`，如提示缺少 `gdown` 等命令，先使上面的 venv Scripts 进入 PATH）。不要用来源不明的网盘整合包。下载 HumanML3D 仓库，解压 texts.zip 并按官方 README 复制到 `dataset/HumanML3D`，确保 `Mean.npy`、`Std.npy`、文本与 split 文件等在其预期位置。

MDM 可先使用官方 text-only 数据准备方法；**DiP 需要从真实 HumanML3D 动作数据读取初始前缀**，因此要按官方 HumanML3D 指南合法准备 `new_joint_vecs` 等完整测试数据，光下载权重和文本不够。数据集准备成本较高，先试 MDM。

选一个权重，将解压后的目录放在仓库 `save/`，保留 `.pt` 同目录的 `args.json`。不要修改扩散步数来冒充 50/10 步模型。DiP 用官方无目标条件权重。

还需提前缓存文本编码器。若选择 BERT 版 MDM 或 DiP，在环境中联网执行：

```powershell
& $py -c "from transformers import AutoTokenizer,AutoModel; n='distilbert/distilbert-base-uncased'; AutoTokenizer.from_pretrained(n); AutoModel.from_pretrained(n)"
```

若选择 CLIP 版 MDM，则执行：

```powershell
& $py -c "import clip; clip.load('ViT-B/32',device='cpu',jit=False)"
```

这只是本机文件下载，不启动远程推理或 GPU 实例。首次安装下载若无法访问上游，需处理本机网络或从可信官方渠道手动缓存文件；生成时不会自动下载资源。

### 3. Blender 配置

保持「零云端费用锁定」勾选，选择 `MDM CPU（完全本地）` 或 `DiP CPU（完全本地）`，展开设置：

| 选项 | 示例（改为实际本机路径） |
| --- | --- |
| 独立 Python 可执行文件 | `D:\AI_Motion_CPU\.venv\Scripts\python.exe` |
| MDM / DiP 仓库目录 | `D:\AI_Motion_CPU\motion-diffusion-model` |
| MDM 50步权重 | `D:\AI_Motion_CPU\motion-diffusion-model\save\humanml_trans_dec_512_bert_50steps\model实际编号.pt` |
| DiP 10步权重 | `D:\AI_Motion_CPU\motion-diffusion-model\save\DiP_no-target_10steps_context20_predict40\model000600343.pt` |
| 信任所选官方源码与权重 | 核实来源后勾选 |
| CPU 线程 | 4（可调整） |
| 本地等待上限 | 3600 秒；按需调整，不是预计完成时间 |
| CFG | MDM 2.5 起试；DiP 可试 7.5 |
| 保存库 | 原有动作素材库 |

点击「检查本地配置」只检查路径、args.json 与授权勾选；不代表依赖齐全或模型已经运行。先单段 2 秒、Seed 42，关闭自动拼接，输入 `A person slowly raises both arms.`。生成时强制 CPU，关闭常规 Python 网络连接、禁用 HF/Transformers 在线下载和 WandB、清除常见密钥变量，不使用导演 API；可取消任务，异常时显示子进程日志，不自动切换云端。Python audit hook 不是操作系统沙箱，不信任任意修改后的上游代码。若需要绝对离线，可在资源准备完成后断开电脑网络。

MDM/DiP 仅使用英文提示词。长动作模式每行一段英文（也可用英文分号分隔）；单段不超过 9.8 秒，DiP 至少 2 秒。DiP 使用官方自回归模式，会受初始前缀影响，可能起步并不符合文本。动作缓存仅在相同引擎和配置下复用。MDM/DiP 推理在独立进程中运行，每段重新加载模型；运行速度未经实测。

### 4. 常见问题

- `Offline CPU mode: network disabled`：文本编码器/FFmpeg 或上游其他资源未缓存。先按官方说明完成本机资源下载再重试，不能靠关闭免费锁定解决。
- `ModuleNotFoundError`：检查所填独立 Python，运行该解释器的 `-m pip check` 并核对对应依赖。
- `args.json` 缺失 / 模型类型不匹配：选择官方 HumanML3D 50步（MDM）或无目标 10步（DiP）权重，不修改训练配置。
- DiP 无可用前缀：准备完整 HumanML3D 动作数据；也可先改用 MDM 或程序化模式。
- 生成成功但拼接不理想：先确认骨架命名与绑定，查看动作队列、裁剪、过渡和锁脚；XYZ 推断旋转有固有限制。
- 内存不足：关闭其他程序，降低线程和分段时长，或使用程序化模式。本地推理不是保证所有普通电脑都可运行的方案。

**费用边界：** 免费锁定只覆盖本插件文字动作面板，不能停止此前在魔搭/其他平台已经创建的计费资源，也不保护 FlowHMR 外部服务、其他 AI 精修 API、手动启动的第三方后端。若已有欠费，仍需在平台控制台确认停机/释放计费资源。不要因本地安装失败关闭锁定去尝试付费服务。

## 验证状态

程序化、缓存、离线锁定、22关节转换及通过模拟官方生成器的外部进程链路在 Python 环境测试。未验证真实 MDM/DiP 权重推理、完整依赖安装、Blender UI 注册与重定向效果。此版本为 Preview，不能承诺真实模型可直接运行或与 HY-Motion 同等质量。
