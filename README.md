# TongjiCourseSummary

把录播课视频转成**带时间戳的逐字稿**与**结构化笔记**，全程**视频不落盘**。

面向高校录播平台（如同济 look 智慧教学平台）的课程复盘场景：一门 100 分钟的课，约 30 秒完成转写。

## 特性

- **视频零落盘**：从 HTTP 流直接解码音轨，磁盘上只产生音频与文本
- **双后端可选**：有显卡用本地 FunASR（免费、极快）；没显卡用云端 API（几块钱一门课）
- **中文优先**：本地后端采用阿里 FunASR Paraformer，中文识别与标点质量优于通用 whisper
- **带时间戳**：每句可回溯到原片位置，结论可核验
- **转写前体检**：先判断录播是否真的录到了声音，避免对无声视频做无用功
- **断点续跑**：已完成的讲次自动跳过，中断后可从原处继续
- **热词支持**：注入领域术语表，显著降低专业词汇误识率
- **自动成笔记**：接同济 AI 平台（1M 上下文），逐字稿直接转结构化笔记，并自动纠正术语错误

> **第一次用？直接看 [零基础教程](docs/quickstart.md)**，不需要编程经验。

## 两种后端怎么选

| | 本地 FunASR | 云端 API |
|---|---|---|
| 硬件要求 | NVIDIA GPU（8G 显存以上） | 无 |
| 速度 | 约 180 倍实时 | 取决于网络与服务商 |
| 费用 | 免费 | 约几元 / 门课 |
| 时间戳精度 | 句级 | 句级（部分服务商）或切片级 |
| 适合 | 有显卡、课程多 | 普通笔记本、偶尔用 |

切换只需改 `config.yaml` 里的 `asr_backend`，代码无需改动。

## 实测性能

单卡 RTX 4090 环境：

| 指标 | 数值 |
|---|---|
| 转写速度 | **约 180 倍实时** |
| 98 分钟课程耗时 | 32 秒 |
| 音频抽取 | 98 分钟约 60 秒 |
| 产出规模 | 2.5 万字 / 1900 句 |
| 中间音频占用 | 约 100 MB / 小时 |

## 快速开始

> 零基础用户请直接看 **[docs/quickstart.md](docs/quickstart.md)**，那里有逐步截图说明与常见问题。

### 三步走

```bash
# 1. 克隆
git clone https://github.com/JiayoMa/TongjiCourseSummary.git
cd TongjiCourseSummary

# 2. 装依赖（无显卡时不要装最后一行）
pip install requests numpy pyyaml av
pip install funasr modelscope torch torchaudio   # 仅本地后端需要

# 3. 配置
cp config.example.yaml config.yaml   # Windows: copy config.example.yaml config.yaml
# 编辑 config.yaml，填入 token（获取方式见下）
```

**获取 token**：登录平台后按 `F12` → Console，执行

```js
document.cookie.split('; ').find(c => c.startsWith('_token='))
```

取等号后的值填入 `token`。也可用环境变量 `TCS_TOKEN` 注入。

> `config.yaml` 已在 `.gitignore` 中排除，不会被提交。

### 使用

```bash
# 先体检（强烈建议）：确认视频有声音
python -m src.cli probe --page "<播放页链接>"

# 处理单讲
python -m src.cli lecture --page "<播放页链接>" --course "课程名" --title "第1讲"

# 处理单讲并生成结构化笔记（需配置 agi_api_key）
python -m src.cli lecture --page "<播放页链接>" --course "课程名" --title "第1讲" --summarize

# 整门课批量（需有效 token）
python -m src.cli course <course_id> --summarize

# 转写本地音频
python -m src.cli transcribe audio.wav --timed
```

### 关于自动成笔记

`--summarize` 会调用同济 AI 服务平台（`agi.tongji.edu.cn`）把逐字稿整理成结构化笔记。

配置方式：在 `config.yaml` 填 `agi_api_key`（登录平台 → 订阅计划 → 我的 API Key → 创建）。

实测效果（2.5 万字逐字稿 → 约 8000 字笔记，39 秒）：
- 自动纠正 ASR 术语错误：把谐音误识的专业词还原为正确写法，并在术语表中标注
- 按讲解逻辑分层，保留老师举的例子
- 标出重点强调内容

> ⚠️ 注意：DeepSeek-V4.1-Flash 是思考型模型，`agi_max_tokens` 必须给足。
> 实测设为 4000 时 token 全被 reasoning 消耗，正文返回空字符串；16000 才正常。

Linux 服务器可用脚本一键准备环境：

```bash
bash scripts/setup_server.sh
```

## 输出结构

```
out/
├── 课程名_第1讲.txt              # 纯文本逐字稿
├── 课程名_第1讲_timed.txt        # 每句带 [HH:MM:SS]
├── 课程名_第1讲_timeline.txt     # 每5分钟一节点的时间线骨架
├── 课程名_第1讲_notes.md         # 结构化笔记（使用 --summarize 时生成）
├── 课程名_第1讲.json             # 完整结构化数据（含句级时间戳）
└── manifest.json                 # 进度与错误记录，支持断点续跑
```

## 工作原理

```
课程页 → 课程详情接口 → 讲次列表
                ↓
        播放地址接口（需 token）
                ↓
        视频直链（无需鉴权）
                ↓
    PyAV 流式解码 → 音轨（仅内存）→ WAV
                ↓
        增益归一化 → FunASR → 文本 + 时间戳
```

详细的技术决策与踩坑记录见 [docs/architecture.md](docs/architecture.md)。

## 三个容易踩的坑

1. **必须带 User-Agent**。PyAV 用默认 UA 请求视频会被 CDN 返回非媒体内容，报 `InvalidDataError`。代码已内置。
2. **归一化要设上限**。对真正无声的音频做大幅放大，会把底噪抬成"伪语音"，ASR 输出整段重复幻觉。默认上限 4 倍。
3. **先体检再批量**。不同讲次的录播质量可能天差地别，有的讲次设备根本没采到声音，这种情况任何 ASR 都救不回来。

## 适用范围与边界

本项目只处理**你有权访问**的课程内容。

- 生成物仅供个人学习复盘，**不应公开分发**——课程内容的著作权属于授课教师与学校。
- 工具本身不绕过任何访问控制：token 由使用者本人提供，与正常浏览行为一致。
- 请遵守所在平台的服务条款。

## 技术栈

`PyAV` 流式解码 · `FunASR Paraformer` 中文识别 · `ModelScope` 模型分发 · `PyTorch`

## License

MIT（仅覆盖代码；课程内容不在此列）
