# 快速上手（零基础版）

这份文档假设你**没有编程经验**。照着做就行，不需要理解原理。

整个过程分三步：**装环境 → 填配置 → 跑一条命令**。

---

## 先判断你属于哪种情况

| 你的情况 | 推荐路线 | 大概耗时 |
|---|---|---|
| 有 NVIDIA 显卡（8G 显存以上） | **路线 A：本地转写** | 首次 20 分钟，之后每门课几分钟 |
| 没有显卡，普通笔记本 | **路线 B：云端转写** | 首次 10 分钟，之后每门课几块钱 |
| 完全不想在自己电脑装东西 | 路线 C：借一台有显卡的机器 | 见文末 |

不知道有没有显卡？Windows 按 `Win+R` 输入 `cmd`，然后输入：

```
nvidia-smi
```

有输出（能看到显卡型号）就是有；提示"不是内部或外部命令"就是没有。

---

## 第一步：安装 Python 和依赖

### 1.1 装 Python

打开 https://www.python.org/downloads/ ，下载 3.10 或更高版本。

**Windows 安装时务必勾选 "Add Python to PATH"**（这一步漏了后面全都会失败）。

装完验证：打开命令行（`Win+R` → `cmd`），输入

```
python --version
```

能看到版本号就成功了。

### 1.2 下载本项目

在命令行里执行（把路径换成你想要的存放位置）：

```
cd D:\
git clone https://github.com/JiayoMa/TongjiCourseSummary.git
cd TongjiCourseSummary
```

没装 git？也可以直接在 GitHub 页面点 **Code → Download ZIP**，解压后进入该文件夹。

### 1.3 安装依赖

```
pip install requests numpy pyyaml av
```

**路线 A（有显卡）** 还要再装转写引擎（约 3 GB，耐心等）：

```
pip install funasr modelscope torch torchaudio
```

**路线 B（无显卡）** 不需要装上面这些，直接跳到第二步。

---

## 第二步：填配置

### 2.1 复制配置模板

Windows：

```
copy config.example.yaml config.yaml
```

macOS / Linux：

```
cp config.example.yaml config.yaml
```

### 2.2 拿到你的 token

1. 浏览器登录 look 平台，随便打开一门课
2. 按 `F12` 打开开发者工具，点上方 **Console**（控制台）标签
3. 粘贴下面这一行，回车：

```js
document.cookie.split('; ').find(c => c.startsWith('_token='))
```

4. 会返回类似 `_token=eyJhbGciOi...` 的内容，**复制等号后面那一长串**

> token 有时效（通常几小时）。如果报错"鉴权失败"，重新走一遍这步。

### 2.3 编辑 config.yaml

用记事本打开 `config.yaml`，改两个地方：

```yaml
token: "把刚才复制的贴在这里"
```

如果你走**路线 B（云端）**，再改这三行：

```yaml
asr_backend: "cloud"
api_base: "https://api.siliconflow.cn/v1"
api_key: "你的 API key"
api_model: "FunAudioLLM/SenseVoiceSmall"
```

> 云端服务可选：OpenAI、硅基流动（SiliconFlow）等任何兼容 OpenAI 接口的服务。
> 硅基流动注册有免费额度，中文识别效果不错，价格也便宜。

保存文件。

---

## 第三步：跑起来

### 3.1 先体检（强烈建议）

打开课程播放页，复制地址栏的链接（形如 `https://look.tongji.edu.cn/livingroom?course_id=...&sub_id=...`），然后执行：

```
python -m src.cli probe --page "粘贴你的链接"
```

看到 `"usable": true` 就说明这个视频有声音、可以处理。

> **为什么要先体检**：有些录播设备根本没录到声音（实测遇到过整堂课都是静音的）。
> 这种情况任何工具都救不回来，先确认能省下大量时间。

### 3.2 生成文字稿

```
python -m src.cli lecture --page "粘贴你的链接" --course "课程名" --title "第1讲"
```

几分钟后，`out/` 文件夹里会出现：

- `课程名_第1讲.txt` —— 纯文字稿
- `课程名_第1讲_timed.txt` —— 每句带 `[时:分:秒]`，方便回查视频
- `课程名_第1讲_timeline.txt` —— 每 5 分钟一个节点，快速看全课结构
- `课程名_第1讲.json` —— 完整数据，可导入其他工具

### 3.3 顺便生成笔记（推荐）

如果你已经在用学校的 AI 平台（agi.tongji.edu.cn），可以让程序直接把逐字稿整理成笔记：

**第一步**：去 https://agi.tongji.edu.cn → 左侧「订阅计划」→「我的 API Key」→ 创建，复制 `sk-` 开头的密钥

**第二步**：在 `config.yaml` 里填上：

```yaml
agi_api_key: "sk-你的密钥"
```

**第三步**：加一个 `--summarize` 参数：

```
python -m src.cli lecture --page "粘贴你的链接" --course "课程名" --title "第1讲" --summarize
```

会多生成一个 `课程名_第1讲_notes.md`，里面是分好章节的笔记。

**它有多好用**：实测把 2.5 万字的原始逐字稿丢给它，39 秒出一份 8000 字的笔记，而且会**自动纠正语音识别的错误**——把谐音误识的专业术语还原成正确写法。老师举的例子、强调的重点都会保留。

> 小提示：程序会自动用学校的额度，你不需要额外付费。如果报错说"正文为空"，是 token 预算不够，把 `config.yaml` 里的 `agi_max_tokens` 改成 16000。

### 3.4 整门课批量处理（进阶）

如果你知道课程 ID（链接里 `course_id=` 后面那串数字）：

```
python -m src.cli course 12345
```

程序会自动列出所有讲次、逐个处理。中断了也不要紧，重新执行会**跳过已完成的**。

---

## 常见问题

**Q：报错 `No module named 'requests'`**
依赖没装好。回到第一步执行 `pip install requests numpy pyyaml av`。

**Q：报错 `鉴权失败 (HTTP 403)`**
token 过期或没填对。重新执行 2.2 拿新 token。

**Q：报错 `转写结果为空：VAD 判定该音频无人声`**
这个视频本身没有声音。不是程序问题，换一讲试试。

**Q：转写出来有很多错别字，特别是专业术语**
正常。语音识别对专业词汇本来就容易错。解决办法是在 `config.yaml` 里填 `hotwords`：

```yaml
hotwords: "卷积神经网络 反向传播 梯度消失 注意力机制"
```

把课程里的专业词用空格隔开填进去，能明显改善。

**Q：跑得特别慢**
- 路线 A 检查是否真的用了显卡：`python -c "import torch; print(torch.cuda.is_available())"`，应该是 `True`
- 路线 B 慢通常是网络问题，与算力无关

**Q：云端转写要花多少钱**
按量计费，一门 2 小时的课大约 2 小时音频。不同服务商价格不同，一般在几元人民币量级。

**Q：能不能自动总结成笔记，而不只是文字稿**
工具负责把视频变成文字。文字稿生成后，你可以把它贴给任何 AI 助手（如 DeepSeek、ChatGPT），让它帮你整理成结构化笔记——效果通常比自己读一遍好。

---

## 路线 C：没有显卡怎么办

三个选择：

1. **用云端后端**（推荐，最简单，几块钱一门课）
2. **借实验室的机器**：装好环境后，把 `src` 文件夹拷过去跑
3. **用学校机房**：部分机房有 GPU，但需要能装 Python 包

---

## 使用边界

这个工具只帮你处理**你自己有权限访问**的课程。

- 生成的文字稿仅供个人复习，**不要公开传播**——课程内容的著作权属于老师和学校
- 工具不绕过任何访问控制，用的是你自己的登录状态
- 请遵守学校平台的使用条款

---

## 还有问题？

提 issue：https://github.com/JiayoMa/TongjiCourseSummary/issues

提问时请附上：报错信息、你走的是哪条路线、Python 版本。
