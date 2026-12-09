# AI Keyframe Animator 4.2.0 · 魔搭 HY-Motion 创空间部署包

这是用户自行部署的 Gradio 动作推理服务，不是已经上线的公共免费 API。
支持插件中的「魔搭创空间 HY-Motion（独立部署）」后端和 HF 配额不足时的授权备用。
不需要在运行 Blender 的电脑上下载模型或安装 PyTorch。

## 先核对算力与许可

- 魔搭创空间：https://modelscope.cn/studios
- 创空间官方入门说明：https://modelscope.cn/posts/434564
- 官方 HY-Motion：https://github.com/Tencent-Hunyuan/HY-Motion-1.0
- 魔搭动作模型：https://www.modelscope.cn/models/Tencent-Hunyuan/HY-Motion-1.0/summary
- 模型、代码和各依赖的许可须由部署者确认。此包不含模型权重、平台账号或 API 密钥。
- 官方 GPU 显存最低参考：Lite 24GB、Standard 26GB，不含额外提示词优化；推荐先测试短英文提示和 2 秒动作。
- 免费 CPU 创空间不足以作为本包的 GPU 推理服务。xGPU 需要使用资格、足够显存，并受平台免费时长和休眠等限制。
- 如果选择付费云资源，部署、唤醒、访问、模型准备、推理都可能产生费用。请查看资源价格、额度、自动休眠和停止方式。
- 建议选择支持 CUDA 的 Linux GPU 环境，Python 3.10/3.11，PyTorch 与官方 2.5.1 / torchvision 0.20.1 组合兼容。
  requirements.txt 保留平台现有 PyTorch/CUDA，不自动替换其驱动。需要留足系统内存及约 50–60 GB 以上磁盘空间（随环境变化）。
- 本地 Gradio 6.5.1 的模拟 HTTP/SSE 往返已通过；实际魔搭 SDK、镜像、xGPU、模型依赖和 GPU 推理尚未验证。

## 方法 A：创空间网页部署

1. 下载并解压本包，在魔搭创建自己的 Gradio 创空间。优先使用私有/受保护的空间或仅授权用户能访问的服务。
   将目录中的 app.py、prepare_models.py、smpl_format.py、requirements.txt、packages.txt、README.md、LICENSE、
   THIRD_PARTY_NOTICES.md 及可选 notebook_generate.py 上传到创空间仓库根目录。
   不要把整个 ZIP 作为唯一应用文件，也不要上传模型下载目录。
2. 在部署配置中选择与依赖兼容的 Gradio SDK（本包固定 gradio==6.5.1），
   选择合适的 CUDA 镜像和 GPU/xGPU。若平台没有该 SDK 或镜像，需先解决版本兼容问题。
   不要在不知情的情况下选择付费资源。没有免费 GPU 资格时，可考虑方法 B。
3. 在创空间「密文变量」中设置 AI_MOTION_ACCESS_KEY。该密钥由你自己生成，至少24个字符，推荐32字节随机值。
   可在有 Python 的设备终端执行：
   python -c "import secrets; print(secrets.token_urlsafe(32))"
   不要使用 HF Token、魔搭账户 Token 或 DeepSeek Key 作为这个密钥。
4. 阅读上游许可并确认符合使用条件后，设置普通环境变量 AI_MOTION_ACCEPT_LICENSE=yes。
   AI_MOTION_MODEL=HY-Motion-1.0-Lite（默认）或 HY-Motion-1.0。
   AI_MOTION_KEEP_MODEL=0（默认；动态 GPU 每次请求加载，完成后释放本程序模型引用）。
   固定 GPU 服务可在自行验证后选择 AI_MOTION_KEEP_MODEL=1，避免反复加载。
   AI_MOTION_DATA_DIR 可指向平台允许的持久存储目录；否则使用应用目录 .motion_runtime。
   不保证免费创空间重建/休眠后保留该目录。
5. 启动后，在创空间网页填写刚才的独立访问密钥，点击「准备模型」。
   此步骤克隆腾讯官方 GitHub 仓库、下载官方动作模型和 Qwen3-8B（魔搭），
   下载精确的 OpenAI CLIP 编码器（HF Hub 文件下载，不使用 HF ZeroGPU 推理）。
   若平台提供终端，亦可在允许的环境中执行 python prepare_models.py，以便查看完整日志。
   模型和依赖需要数十 GB。若准备超时或构建失败，先检查日志与存储；不要连续重复点击。
6. 点击「检查配置与权重」。显示 ok=true、weights_present=true 才说明文件准备就绪，
   不是实际 GPU 推理成功的保证。先在网页试一次 2 秒英文动作（如 A person slowly raises both arms.）。
7. 从创空间网页「Use via API / 查看 API」复制实际运行的 HTTPS Gradio 根地址。
   不能填 https://modelscope.cn/studios/用户名/项目名，也不能填模型详情页。
   接口为 /gradio_api/call/ai_motion_health 和 /gradio_api/call/ai_motion_generate。
   若空间平台登录/私有访问控制导致插件无法连接，请使用平台允许的授权访问方式；
   本包没有自动绕过魔搭平台登录的功能。应用密钥只保护本应用的操作入口，不能代替平台访问控制。

## Blender 设置

从磁盘安装独立的 4.2.0 插件 ZIP。在「HY-Motion 后端 / Token / 备用设置」：
- 引擎：魔搭创空间 HY-Motion（独立部署）
- 魔搭运行地址：上述实际 HTTPS 根地址
- 创空间访问密钥：AI_MOTION_ACCESS_KEY 的值
- 模型：和 AI_MOTION_MODEL 完全相同
- 代理：留空使用系统设置；DIRECT 表示直连
- 点击「测试当前后端」，再生成短英文单段动作。

如果希望 HF 官方后端额度不足时使用魔搭：
选择 HF 官方后端，填本人 HF Token；「云端额度不足时」选「切换魔搭创空间」；
再配置以上魔搭地址/独立密钥/模型，点击「测试备用后端」。
仅在明确 HF 配额错误时切换。同一生成任务已完成的片段保留，后续段留在魔搭。
不会自动轮换账号、把 HF Token 发送给魔搭、或在不明网络错误时自动向另一服务重复提交。
若魔搭自身限额不足或推理失败，任务停止并保留先前已生成的片段。
取消等待不等于服务器取消任务；检查服务端日志和资源用量。

## 方法 B：魔搭 GPU Notebook 手工生成（无需公开服务）

仅适用于拥有可用且显存足够的 GPU Notebook 资源的账号。
将本包解压到 Notebook 环境，在适配官方 HY-Motion 的 CUDA/Python 环境中安装依赖，
并保证 git、git-lfs 可用。阅读许可后执行：

```bash
pip install -r requirements.txt
export AI_MOTION_ACCEPT_LICENSE=yes
export AI_MOTION_MODEL=HY-Motion-1.0-Lite
python prepare_models.py
python notebook_generate.py --prompt "A person slowly raises both arms." --duration 2 --seed 42 --out raise_arms.hymotion.json
```

下载得到的 .hymotion.json，保存至 Blender 的动捕素材库目录，再扫描并入队。
这一路线不需要创空间地址或独立访问密钥，但仍受 Notebook 自身的 GPU 配额与环境限制。

## 常见问题

- AUTH：独立访问密钥不匹配。必须在创空间密文配置及 Blender 中填写同一个随机密钥。
- LICENSE：尚未明确接受上游模型许可。
- NOT_READY / PREPARE：检查依赖、模型路径、磁盘、网络和日志。模型权重检查只是基础完整性检查。
- GPU：没有可用 CUDA 或显存不足；选合适资源，先用 Lite + 短动作。不能靠修改配置伪造显存。
- HTTP 404/405：运行地址、API 路径或 Gradio SDK 版本不符。
- HTTP 429 / 502 / 503：平台限流、额度、休眠或资源问题；按平台规则处理。
- INFERENCE：检查实际运行日志。当前包没有做真实 GPU 推理验证。
- 模型准备需从官方 GitHub、魔搭及 HF Hub 下载，不意味着整套流程完全离线或永久免费。

## 安全和版本

不要公开独立访问密钥，不要将账户 Token 写入源码。仅连接自己或明确授权的服务。
应用有独立密钥检查、单任务模型锁、有限队列。HTTPS 由部署平台负责。
公开空间仍可能被无效请求占用队列或唤醒计费；应结合平台访问限制。
真实 GPU、魔搭构建/权限、Notebook 环境及 Blender 界面均需用户实测。
