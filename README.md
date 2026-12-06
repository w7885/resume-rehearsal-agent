# 历历在练

面向大学生实习与毕业求职的简历修改 Web 应用，内嵌团队自主实现的任务型 Agent。用户提供简历、求职方向及可选岗位描述后，通过对话补充经历；Agent 基于材料追问、提出有依据的改写，经用户明确确认并通过后端校验后更新当前稿，支持预览、复制与 Markdown 下载。

支持本地运行与云端访问。当前账号、会话及稿件联调使用 Supabase；SQLite 用于离线开发与规则回归。现有云端部署采用 Vercel 前端、Render 后端和 Supabase PostgreSQL／Auth。自行部署时，AI 分析需要在后端配置模型 API 与预算开关；不开启模型时，可使用内容保存、预览和 Markdown 导出。可选 Vosk 中文语音转写在后端所在机器执行，转文字后校对并手动发送；语音输出尚未实现。

## 在线访问与部署状态

- [历历在练网站](https://resume-rehearsal-agent.vercel.app)：当前使用 Vercel 分配的子域名；账号入口及可用能力以站点实际配置为准。
- 截至 **2026-11-09**，应用版本 `1ee10c4` 在 Render 为 Live，Vercel 对应提交部署成功；正式前端 HTTP 200，后端健康检查返回 `status=ok`。这是一次部署核对记录，不是持续可用保证。
- 已有用户验证记录覆盖注册、邮件验证、登录、密码重置、已存内容刷新／重登恢复、双账号会话列表互不可见，以及语音短句回填且不自动发送。
- 最新修复后的真实文件处理与结果自动读回、完整模型质量、直接跨账号资源访问和并发稳定性仍需分别验收。健康检查正常不等于全部业务通过。

当前用于课程展示和小范围试用，不以现有记录承诺生产级可用性、完全避免虚构或提升录用率。

## 项目文档

- [软件需求规格说明书](docs.2/软件需求规格说明书.md)：目标用户、功能范围、业务规则与验收标准，包含功能图、界面截图和领域类图。文档记录其编写时的需求基线，实际能力与验收状态应结合对应代码版本核对。
- [系统设计说明书](docs.2/嘿嘿嘿队_系统设计说明书.pdf)：系统架构、模块职责、关键流程、接口及需求追踪。
- [数据库设计说明书](docs.2/嘿嘿嘿队_数据库设计说明书.pdf)：数据结构、关系约束、事务及数据维护设计。
- [业务 API 文档](backend/API.md)：业务接口、字段及错误说明。

## 产品原型

高保真原型包含前台应用与管理后台，共 45 张页面及状态画板，附逐页交互、文本和业务规则说明。

- [前台应用：改写建议与确认](https://www.figma.com/proto/VBD4ohBQOFc0EL7ogTMkyN/%E5%8E%86%E5%8E%86%E5%9C%A8%E7%BB%83%EF%BD%9C%E9%AB%98%E4%BF%9D%E7%9C%9F%E5%8E%9F%E5%9E%8B?node-id=37-686&t=uKplzLFQNCMlOiFL-1&scaling=min-zoom&content-scaling=fixed&page-id=36%3A248&starting-point-node-id=37%3A1944&show-proto-sidebar=1)
- [管理后台：概览](https://www.figma.com/proto/VBD4ohBQOFc0EL7ogTMkyN/%E5%8E%86%E5%8E%86%E5%9C%A8%E7%BB%83%EF%BD%9C%E9%AB%98%E4%BF%9D%E7%9C%9F%E5%8E%9F%E5%9E%8B?node-id=37-3713&t=MyBB0pmAm08z831d-1&scaling=min-zoom&content-scaling=fixed&page-id=36%3A248&starting-point-node-id=37%3A3713&show-proto-sidebar=1)

以上链接指向同一 Figma 文件中的「高保真 · 前台与后台 · 2026-11-21」页面。原型使用构造数据和预设状态演示，实际功能以对应代码及运行环境为准。

> 访问状态：原型交付时网页提示等待同步，云端同步、外部访问及在线逐路径播放仍待核对。

## 界面预览

![历历在练界面：左侧会话列表、中间简历修改对话、右侧当前稿预览](assets/screenshots/resume-agent-chat.png)

通过对话补充经历、回答具体问题，并在右侧查看当前稿。输入区支持文字、附件和语音输入。

## 当前功能

| 功能 | 当前状态 |
|---|---|
| 对话式交互 | 支持创建、重命名、重开会话及恢复已保存消息与附件 |
| 账号与云端保存 | 远程模式支持邮箱注册、验证、登录、密码重置及按账号保存；受邀／开放访问由部署配置决定 |
| 多轮对话记忆 | 保存当前会话的问答、补充事实与处理进度，支持反馈调整和重开恢复；不承诺任意自然语言都能正确定位 |
| 整份简历检查 | 默认检查技能、项目／实习、自我评价／个人优势；基本信息、教育及奖项保留原文，点名现有教育／奖项章节后可整理；支持跳过或再次调整 |
| 语音输入 | 浏览器录音后发送到后端，由 Vosk 转为文字；本地部署在本机处理，远程部署在服务器处理；保留输入草稿，校对后手动发送，最长 60 秒，支持取消与失败重试；无语音输出 |
| 文字简历 | 支持直接粘贴到聊天；无稿件历史时识别候选文字，确认用途后原样建立初始稿并分析 |
| 文档与图片 | 支持 Markdown、DOCX、PDF、PNG／JPEG；DOCX／文字型 PDF 可提取文字，PNG／JPEG 可选用 `deepseek-flash` 转录，扫描页仍只本地预览 |
| AI 文本分析 | 配置模型并启用预算开关后，根据个人材料和岗位要求追问、提出改写 |
| 联网岗位参考 | 平台配置可用且当前会话由用户主动允许后，按需搜索与读取岗位参考；岗位资料不作为个人经历事实 |
| 建议确认与依据 | 接受、拒绝或要求调整；检查目标、来源版本及用户答复范围，明确接受后才更新当前稿 |
| 当前稿 | 自动保存、版本冲突处理、编辑、安全预览、复制及 Markdown 下载 |
| 失败与恢复 | 保存失败保留输入；分析按已保存消息启动，支持停止、请求重放及迟到结果保护 |

自动分类每份材料最多读取 12000 字符；超出、未完整提取或多份简历无法确定用途时保留附件并询问，不截取后当完整简历导入。整体替换支持 Markdown，以及完整提取且无警告的 DOCX／文字型 PDF；图片转录结果暂不作为整体替换候选。

原始消息、待确认材料、改写建议与当前稿分别保存。上传成功不代表已识别，文字可读不代表用途已确认，生成建议也不等于已经修改正文。

## 技术结构

- 前端：TypeScript、React、Vite。
- 后端：Python、FastAPI、Uvicorn；业务接口与 Agent 在同一个后端服务中运行。
- 数据：当前本机联调与云端使用 Supabase PostgreSQL／Auth，保存会话、原件、来源快照、稿件、建议、运行事件及项目费用记录；SQLite 保留用于离线开发和规则回归。
- 模型：当前客户端默认使用 DeepSeek 文本模型；浏览器不持有模型密钥。
- 文档处理：DOCX／文字型 PDF 在后端提取，PDF／图片由后端转图、浏览器预览；PNG／JPEG 在聊天处理中可调用 `deepseek-flash` 转录（`VISION_ENABLED=1`，且确认项目预算），扫描型 PDF 未接入识别。
- 语音输入：Web Audio／AudioWorklet 采集声音并编码为 WAV；FastAPI 校验后由独立 Vosk 子进程离线识别，结果回填输入框，不自动发送。

## Supabase 专项联调（本机前后端＋云端开发库）

> 当前账号和存储联调使用 Supabase，离线规则回归可使用 SQLite。约定同时只有一个后端持有 `lilizaillian-dev` 的执行权。本节的 `scripts/team_dev.py` 与 `config/team/` 仍按既有决定仅保留本机，仓库新检出环境不应依赖它们。

### 三件需要分别对齐的事

| 对齐项 | 队员应使用什么 | 如何确认 |
| --- | --- | --- |
| 源码 | 团队共同的 `main`，或明确约定的功能分支 | 比较启动输出的分支、提交号与 `modified` 状态 |
| 联调启动入口 | `scripts/team_dev.py`，以候选提交实际包含的文件为准 | 缺配置明确报错，不静默进入离线界面 |
| 数据与账号 | 同一独立开发项目的 Auth 和 PostgreSQL | 比较 `check` 输出的 `Team target` 指纹；各成员使用自己的测试账号 |

本机运行的是当前检出的源码。若 `main` 比线上更新，本机展示更新后的功能；若要复现一次线上发布，应先取得前后端对应的准确提交，再在干净工作区检出该版本。拉取代码不会下载平台运行实例、密钥或正式用户数据，也不会使正式账号自动出现在开发项目。

**当前并行限制：** 当前工作区已实现 PostgreSQL 单活动执行者保护：后端启动先取得专用数据库会话锁，再执行恢复；第二个活动后端不能取得执行权。失去连接的旧执行者停止任务，写入与费用操作继续核验执行版本；接手需要重新启动后台。本轮本机已使用 v20，正式站实际运行版本另行核对。团队仍应协调启停，不启动多个 worker；前端各自本地修改不受此限制。

专项联调使用：**本机 React 前端 → 本机 FastAPI 后端 → Supabase 开发项目的 Auth／PostgreSQL**。本机可以验证登录注册和云端保存。源码版本与运行配置分别管理；`git pull` 不会下载平台密钥或自动连接正式数据库。

团队统一使用一个**独立的 Supabase 开发项目（约定名称：`lilizaillian-dev`）**，由维护者创建并分发同一项目的开发配置，队员不各自连接不同项目。仓库仅提供模板；真实开发项目连接信息由维护者私下统一分发，不随仓库公开，也不会自动复制正式数据。开发账号和会话与正式站点分别保存，看到相同登录界面不代表两个环境共用账号或数据。项目显示名称不是连接地址，实际连接值以创建后平台分配的项目URL和连接信息为准。

### 维护者首次准备

1. 创建 Supabase 开发项目，启用邮箱密码认证与邮箱验证；需要向外部队员邮箱发送注册／重置邮件时配置自定义 SMTP。
2. 在 Auth 的 URL Configuration 中将开发 Site URL 和允许的回调地址设为 `http://127.0.0.1:5173/`，保持正式项目的地址不变。
3. 向队员私下提供开发项目 URL、publishable key，以及带 TLS 的 **Session pooler** 数据库连接串。数据库密码只能放后端；前端只能放公开的 Auth 配置。团队自行控制开发项目的访问权限，不把正式凭据写入模板。
4. 后端首次连接开发库时会执行现有建表／迁移。已有数据时先备份；SQLite 历史不会自动导入，开发数据库也不会自动同步正式数据。

### 验证码注册联调

先在开发 Supabase 的 **Authentication → Email Templates → Confirm sign up** 保存当前模板。联调期间可在现有正文中加一行 `<p>你的注册验证码是 <strong>{{ .Token }}</strong>。</p>`，让同一开发项目的旧页面仍可使用邮件链接。随后在 `frontend/.env.team` 设置 `VITE_SIGNUP_VERIFICATION=code` 并重启前端。该开关用于开放注册，默认值 `link`。切换正式环境时分别配置对应的邮件模板和前端构建环境。

在开发环境用能收信的测试邮箱验证原页输入、错误或过期验证码、重新发送，以及邮箱验证后用密码登录。完成旧页面切换后，可从注册确认模板移除 `{{ .ConfirmationURL }}`。密码重置使用独立的 **Reset password** 模板。

### 队员首次配置

安装 Node.js 24、Python 3.13。在项目根目录执行：

```powershell
python -m venv backend/.venv
.\backend\.venv\Scripts\python.exe -m pip install -r backend/requirements.txt -r backend/requirements-voice.txt
.\backend\.venv\Scripts\python.exe backend/scripts/setup_voice_model.py
npm --prefix frontend ci
.\backend\.venv\Scripts\python.exe scripts/team_dev.py init
```

`init` 从 `config/team/` 复制模板到 `backend/.env.team` 与 `frontend/.env.team`，已有文件保持不变。这两个实际配置文件已被 Git 忽略。填写时：

| 文件 | 必须核对的配置 |
| --- | --- |
| `backend/.env.team` | `APP_MODE=development`，开发项目的 `SUPABASE_URL`、`SUPABASE_PUBLISHABLE_KEY`、`DATABASE_URL`；连接串含 `sslmode=require` 或 `verify-full` |
| `frontend/.env.team` | `VITE_APP_MODE=remote`，同一开发项目的 `VITE_SUPABASE_URL` 和 `VITE_SUPABASE_PUBLISHABLE_KEY` |
| 两边一致 | API 地址 `http://127.0.0.1:3001`；前端固定为 `http://127.0.0.1:5173`；注册模式均为 `open`，或均为 `invited` 并在后端配置受邀邮箱 |

值中包含空格时可使用成对引号；模板不执行Shell插值，不在值后面添加行内注释。检查配置：

```powershell
.\backend\.venv\Scripts\python.exe scripts/team_dev.py check
```

缺文件、空连接信息、前后端项目不一致或运行模式错误都会阻止启动，**不会退回 SQLite**。`check` 仅检查配置，不访问数据库、验证登录或调用模型；它也不能证明填写的是开发库，维护者必须自行核对项目。

### 专项启动与验收

先核对候选版本，再分别在两个终端的项目根目录启动：

先在当前工作区执行 `git status --short --branch`。有自己或队友的未提交成果时先保留并处理，不能直接切分支覆盖。工作区干净后，更新团队集成基线：

```powershell
git switch main
git pull --ff-only origin main
python scripts/team_dev.py version
```

`--ff-only` 失败时先检查分叉，不用强制覆盖。开始个人功能时从该基线创建功能分支；同步已有功能分支则先审查差异并按团队规则集成，不能把新建分支命令当作日常更新方式。

每次更新后按依赖变化执行 `npm --prefix frontend ci` 和后端依赖安装，再运行 `check`。实际 `.env.team` 与已下载的语音模型保留，通常无需重新填写。后端代码更新后手动停止旧后端再启动；使用端口5173的团队前端，不能同时保留旧服务后转到5174。重启前先确认没有队友正在分析，避免中断已开始的任务。

```powershell
# 终端一：本机后端，加载 backend/.env.team
.\backend\.venv\Scripts\python.exe scripts/team_dev.py backend
```

```powershell
# 终端二：本机前端，加载 frontend/.env.team
.\backend\.venv\Scripts\python.exe scripts/team_dev.py frontend
```

打开 `http://127.0.0.1:5173/`，应出现登录／注册页面；使用**开发环境账号**登录，保存一条脱敏测试消息，刷新并重新登录后核对恢复。再用第二个账号检查列表隔离；完整权限、材料处理和模型质量另按用例验证。没有 Supabase 开发项目或配置不完整时，先完成准备，不使用正式库充当可清理的测试库。

端口被旧进程占用时，先在原终端按 Ctrl+C 停止对应进程；脚本不杀其他进程、不改端口。旧的 `VITE_APP_MODE=local` 环境变量不会覆盖团队启动器加载的配置。修改配置后重启对应进程，不能只刷新页面。

团队模板默认启用AI分析、图片识别和语音。维护者首次填写开发用模型密钥，并核对共享预算；当前团队开发上限为491分，已在原总预算中预留，不是每个队员各491分，也不因新库或重启清零。配置一次后，用户无需逐次启用服务；发送内容才按需调用模型，麦克风由用户点击开始录音。启动器会检查模型/预算前提及语音依赖，缺失时明确阻止后端启动，不静默以缺功能状态提供服务。联网供应商配置和每会话许可独立保留，不能仅因模型开启就自动授权联网。

开发模式仅允许本机 HTTP 回环地址，并继续核验 Supabase 身份、邮箱状态、来源及数据归属。正式 `APP_MODE=remote` 仍要求 HTTPS；Render／Vercel 环境拒绝后端开发模式。生产前端构建也不接受 HTTP 后端地址。团队脚本仅用于本机，不作为 Render 的启动命令。

若浏览器能登录，但随后提示“工作台暂时无法核对账号”，先区分数据库连接与 Auth HTTP 请求。`APP_MODE=development` 下的后端认证请求会读取 HTTPX 支持的代理／证书环境变量，以适应本机网络；代理必须是团队信任的配置，证书验证保持开启。修改代理环境后需要从新终端重启后端。正式 `remote` 模式不读取这些环境配置；不要通过关闭 TLS 校验或跳过账号核验解决网络问题。

### 协作与发布

启动的 `Code` 行显示当前分支、提交号与 `modified`：为 `True` 表示运行目录含未提交成果，不能只凭提交号宣称与队友或线上完全一致。`version` 不需要密钥，不联网，也不会替你拉取。`Team target` 是不含密码的连接目标指纹；队员指纹不同时先检查配置，不能通过切回SQLite绕过问题。指纹一致仅证明连接目标相同，不证明账号权限、连通性或业务验收通过。

验收一次队员接入：比较版本与目标 → 登录该队员自己的开发账号 → 保存脱敏测试消息 → 刷新重登后找回 → 切换另一队员账号核对隔离。需要验证AI时使用现有共同预算，不能因换电脑、换账号或新建数据库而重置额度。外部模型密钥、SMTP与数据库密码由维护者一次性私下交接；普通用户不用逐次开启服务。

本轮启动规范和最近修复仍是本地未提交成果，队友现在拉取 `main` 尚不能得到；提交、推送并合入共同分支后才能按本节接入。发布需再选择通过验收的提交，不能把“推送到GitHub”当成“线上已更新”。

日常迭代使用 SQLite。合并后 C 验收固定候选版本，按改动范围补做本节联调，确认后发布同一提交。不要提交实际 `.env.team`、模型密钥、数据库或测试用户的真实简历。

`frontend/vercel.json` 禁用 Git 触发的 Vercel 自动部署，需合并后在后续提交中生效；已有线上版本继续运行。Render 的自动部署开关需要在平台单独设为 `Off`，本仓库配置不能证明手工创建的服务已经关闭。手动发布前后端时，选择一致的业务版本，并保留数据库备份与恢复方式。

## 单机 SQLite 模式（日常开发／本地验收）

团队三人日常各自使用 SQLite，不显示云端登录。C 检出准确候选提交后用同一方式启动。认证和 PostgreSQL 的验收按上方专项流程执行；不需要先建设 Docker 或常驻测试网站。

需要安装 Git、Node.js 24 和 Python 3.13。以下命令以 Windows PowerShell 为例；其他系统需调整虚拟环境的 Python 路径。依赖以 `frontend/package-lock.json` 与 `backend/requirements.txt` 为准。

先获取源码：

```powershell
git clone https://github.com/w7885/resume-rehearsal-agent.git
cd resume-rehearsal-agent
```

前后端分别在两个终端运行。下文“项目根目录”指克隆得到的 `resume-rehearsal-agent` 目录。

### 1. 基础后端：先检查保存与预览

首次准备环境，在项目根目录执行：

```powershell
cd backend
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
```

已有环境时直接在 `backend` 目录启动。以下模式关闭真实分析，不要求模型密钥：

```powershell
$env:APP_MODE = "local"
$env:DATABASE_URL = Join-Path (Get-Location).Path '.local/team-local.sqlite'
$env:AGENT_ENABLED = "0"
$env:AGENT_BUDGET_CONFIRMED = "0"
$env:VISION_ENABLED = "0"
.\.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 3001 --workers 1
```

### 2. 前端

另开终端，从项目根目录执行：

```powershell
cd frontend
npm ci
$env:VITE_APP_MODE = "local"
Remove-Item Env:VITE_API_BASE_URL -ErrorAction SilentlyContinue
npm run dev:local
```

`npm run dev` 与 `npm run dev:local` 均调用 Vite，作为日常本地入口。核对普通 Vite 模式读取的环境文件没有云端 API 地址，联调配置保留在 `.env.team`。Supabase 联调使用上方 `scripts/team_dev.py` 命令。

前后端启动后，打开 [聊天页面](http://127.0.0.1:5173/)。

前端固定监听 `127.0.0.1:5173`，把 `/api` 代理到 `127.0.0.1:3001`；端口被占用时不会自动换端口。停止对应服务可在其终端按 Ctrl+C。修改后端代码或配置后，需要重启实际进程才能生效。

### 3. 可选：启用真实文本分析

调用模型会产生费用。启用前请确认所用 API Key 的可用额度；已有本机数据时，还需核对累计调用费用。停止原后端后，按以下方式启动。基础保存、预览和导出不要求开启模型。

在原 `backend` 终端保留 SQLite 的运行模式和数据库路径，只在已从项目总账分配本机额度后配置模型。密钥通过隐藏输入读取，不写入命令历史中的明文参数：

```powershell
$env:DEEPSEEK_API_KEY = [System.Net.NetworkCredential]::new("", (Read-Host "输入模型 API Key" -AsSecureString)).Password
$env:AGENT_ENABLED = "1"
$env:AGENT_BUDGET_CONFIRMED = "1"
$env:AGENT_PROJECT_LIMIT_CENTS = Read-Host "输入已分配给本机的预算上限（分）"
$env:VISION_ENABLED = "1"
$env:VISION_MODEL = "deepseek-flash"
.\.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 3001 --workers 1
```

图片识别需要同时启用 `AGENT_ENABLED=1`、`AGENT_BUDGET_CONFIRMED=1` 和 `VISION_ENABLED=1` 并配置密钥；不需要图片识别时，将 `VISION_ENABLED` 设为 `0`。上传只保存原件，后续聊天分析才可能调用识别服务。图片与文本调用计入同一本机费用账本。

后端只读取进程环境变量。[配置样例](backend/.env.example) 用于查阅变量；仅复制为 `.env` 不会自动加载，也不会开启模型功能。

| 配置 | 作用 |
|---|---|
| `DEEPSEEK_API_KEY` | 后端模型凭证；真实值仅本地保存 |
| `AGENT_ENABLED=1` | 允许真实分析入口 |
| `AGENT_BUDGET_CONFIRMED=1` | 表示使用者已确认调用费用与本机累计预算 |
| `AGENT_PROJECT_LIMIT_CENTS` | 本机统一项目账本上限，单位分，最大 3000；不按会话或日期重置 |
| `VISION_ENABLED=1` | 允许识别已保存的 PNG／JPEG；须同时确认调用预算 |
| `VISION_MODEL` | 视觉模型 ID，当前预算费率仅支持 `deepseek-flash` |

开启后，处理所需的文字会发送至配置的模型提供商；启用图片识别时，还会发送所需图片。代码将本机累计调用预算限制在最高 30 元，可通过 `AGENT_PROJECT_LIMIT_CENTS` 设置更低上限。失败且费用未知的调用会保守计入，重启或删除会话不会清零。该账本仅统计经过本应用的调用，不能代替提供商账单，也不能汇总其他机器的费用。

## 使用流程

1. 打开聊天页，说明求职方向，粘贴简历或添加附件。岗位描述可选。
2. 可读附件先按正文自动区分简历、岗位描述与补充材料；内容或用途不明确时才询问。已有稿件时，明确要求用完整新版替换即可执行；仅上传另一份简历则先询问替换还是参考。仅供参考的他人简历不作为个人事实。聊天粘贴简历先定位正文起止行并确认用途；原始消息完整保留，范围外的指令不导入当前稿。
3. 只有一份有效 JD 时，默认按该 JD 确定目标并把岗位正文传入分析，不再重复问岗位；没有 JD 或目标不清时才询问。已明确提供的目标不会被自动覆盖。默认逐段检查整份简历，包括基本信息、教育、技能、项目／实习、自我评价／个人优势及奖项。原文清楚时直接整理或说明保留，信息不足才按该节追问；非经历段不强制回答职责和上线效果。基本信息的排版指当前 Markdown 的字段顺序、标题和列表整理。
4. 对唯一一条当前有效建议且答复对象唯一时，回复“是”“是的”“可以”等简短肯定词即可直接采用，无需再让模型猜测；多条候选、条件或引用表达仍需澄清，过期与范围校验保留。只有确认事务成功后，界面才会反馈当前稿已更新。
5. 采用成功后，Agent 自动检查指定范围内下一段，每回合最多提出一条新建议或一个具体追问；下一条仍须确认才写入。没有待确认建议时回复“继续”可接续；有待确认建议时，“继续”不会代替采用。回复“暂停”或“停止”可暂停，重开后保留已采用进度。原文已清楚时说明保留原因，全部处理后总结；预算不足或接续失败会区分已保存内容与未完成步骤。
6. 在右侧“当前稿”中，按“初版简历｜编辑｜预览”切换对比。初版只读，来自本轮首次导入记录；整体替换后以新版为本轮初版，没有可靠记录时显示暂无初版。初版视图可查看对应上传原件，复制／下载导出当前选中的版本；切换不会覆盖当前编辑内容。

可说“只修改自我评价”“只改基本信息”限定现有章节，或“检查整份简历”恢复整份检查；“第几个项目”的编号仍只计算项目，不会把教育或基本信息算进去。回复“跳过这一节”可明确保留本节原文后接续；若有一条有效待确认建议，会先记录拒绝该建议，不自动采用。个人优势可根据本人其他材料或回答提炼，语言润色不得虚构学历、证书或提高技能熟练度，新增内容仍需有原始依据并经用户确认。

左侧会话列表的“⋯”菜单可删除单个会话，确认后删除消息、已保存附件和当前稿，无法恢复。删除当前会话后回到新对话；删除其他会话不会清空当前输入。发送、保存或分析中先完成或停止任务；会话版本变化时须再次确认。项目累计模型费用不随会话删除而清零。

消息已保存与分析已完成是不同状态。分析中断后原话仍可恢复；相同已保存回合的请求重放只返回既有处理记录，需要继续分析时发送新的用户回合。尚未发送的输入与待上传文件不保证在强制刷新或关闭后恢复。

## 文件与功能边界

- Markdown、DOCX、文字型 PDF 可作为文字材料；提取结果可能部分成功或存在遗漏，支持查看与修正原文。
- PNG／JPEG 可以保存、下载与预览；启用图片识别后，由 `deepseek-flash` 转录为文字并分类。已保存的待识别图片可发送“识别图片”继续处理，不必重传；每轮最多处理 2 张，失败需明确发送“重试识别图片”才再次调用并可能产生费用。识别失败或关闭开关时，可粘贴文字或上传文字型文件。扫描型 PDF 仍只有预览，逐页识别未接入。
- 聊天文字的首次接入检查最近 6 条当前简历代次用户消息，单条上限为 20000 字符；正文起止须匹配唯一完整原文行，含糊或正文中夹指令时先要求分开发送。按明确栏目／项目边界无损分段，不通过模型重写导入正文。较长内容优先以文件上传，不截断导入。
- `.doc` 需另存为 `.docx`。损坏、加密、超限或不可读取的材料会返回提示，不静默当作完整解析成功。
- 明确指定项目序号（如“只优化第二个项目”）或可唯一匹配的完整项目名时，后端限制建议及接受操作的目标，并核对简历引用属于该项目的原文范围。后续明确切换项目可更新范围；无法定位或历史整稿未分段时先澄清，不静默重排旧稿。
- 交付格式为 Markdown，不包含 Word／PDF 导出、原版式还原或模拟面试。
- 已支持本地运行与带账号认证的公网部署；不同环境的模型、联网、图片和语音能力按配置启用。基本路径的验证不能替代全面权限、并发与真实用户效果评估。
- 事实校验不能覆盖所有语义错误，仍可能遗漏无依据的资格证、能力或其他表述。采用建议前请核对原文、数字、职责和资质；能够打开引用不代表整句话均有依据。

## 可选：中文语音输入

远程部署复用同一套离线 Vosk 转写，不调用第三方语音 API，也不消耗模型调用预算。录音会发送到你部署的后端；识别结果只回填输入框，校对后手动发送。

已有 Render 服务需要在 Settings 将 **Build Command** 改为 `bash scripts/render_build.sh`，并在私密环境配置 `VOICE_INPUT_ENABLED=1`。仅更新仓库的 render.yaml 不会自动修改手工创建服务的构建命令。构建脚本安装主依赖；启用语音时额外安装 requirements-voice.txt、下载官方中文小模型，并在隔离子进程中加载模型、识别合成静音作为就绪检查。失败则构建失败，不把缺少模型当作启用成功。模型下载至被忽略的 backend/.local，不进入 Git；不要在 Start Command 中每次下载。关闭语音可设 `VOICE_INPUT_ENABLED=0` 后部署，文字功能不受影响。

免费实例内存有限，CI 的 Linux 模型加载检查不代表 Render 上与 PDF/AI 并发时一定稳定。部署后需用已登录账号检查语音就绪、实际短句转写及内存指标；资源不足时保持文字可用，不自动升级付费服务。联网开关、密钥、会话授权与预算策略保持原样。

语音输入先转成输入框中的文字，保留原有草稿，校对后手动发送；不会自动发送语音或消息。单次最长 60 秒，可取消，转写失败可重试。录音仅在浏览器及后端内存中处理（本地部署为本机，远程部署为 Render 服务器），不写入会话或音频文件；手动发送后的文字沿用普通聊天保存规则。

在 `backend` 目录安装可选依赖和中文模型（首次安装需要联网下载，后续识别离线运行）：

```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements-voice.txt
.\.venv\Scripts\python.exe scripts/setup_voice_model.py
```

重启后端，通过 `/api/voice/status` 核对 `available=true`。配置由进程环境变量读取：`VOICE_INPUT_ENABLED=0` 可关闭；`VOICE_MODEL_PATH` 默认 `.local/voice-models/vosk-model-small-cn-0.22`，相对路径从 backend 起算。模型及下载文件保持在被忽略的 `.local/`，不提交 Git。使用本机 localhost 页面，点击麦克风后授权，再点击“停止并转文字”。未授权或未配置时可继续键盘输入。

当前使用 Vosk 中文小模型，支持普通话输入，不包含语音回复。云端短句录音与文字回填已有用户验证；专有名词、同音字和标点可能识别不准，发送前需要校对，不将基本路径通过扩大为不同口音、噪声或并发效果均已验收。

录音使用单声道、16000Hz、16 位 PCM WAV，接口上限为 **2 MiB（2,097,152 字节）**；60 秒音频约为 1.92MB。识别期间可以取消；切换会话会丢弃旧转写回执，避免文字进入另一会话。首次模型安装后如出现读取权限错误，应核对模型目录的继承权限；Windows 项目内默认采用相对路径加载，减少中文绝对路径兼容问题。

## 检查与测试

### 服务状态

- [后端健康检查](http://127.0.0.1:3001/api/health)
- [前端代理健康检查](http://127.0.0.1:5173/api/health)
- [FastAPI 接口页面](http://127.0.0.1:3001/docs)

`health=ok` 只表示服务可达；`model_configured=true` 只表示读到非空密钥，不能证明凭证有效、提供商已响应或稿件已保存。具体接口、字段与错误见 [业务 API 说明](backend/API.md)。

### 自动化检查

在 `backend` 目录执行，使用隔离测试数据，不调用真实提供商：

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -q
```

在 `frontend` 目录执行：

```powershell
npm test
npm run build
```

GitHub Actions 的 Application checks 包含后端回归、前端测试与构建、独立 PostgreSQL 回归及 Linux 语音构建检查。PR #32 头提交 `09b7eea` 的[检查运行](https://github.com/w7885/resume-rehearsal-agent/actions/runs/42497118876)结果为成功；每次变更应以对应提交的检查为准，不复用旧版本的测试数量作为最新成绩。后端测试使用隔离数据与模拟模型响应，不调用付费提供商。程序测试通过不等于模型在不同岗位上的改写质量已达标。

语音页面测试使用合成中文音频、模拟麦克风和真实本地识别模型，验证文字回填、原有草稿保留且不自动发送；已检查桌面及 375px 页面。云端已有真实短句回填反馈，其他口音、噪声和设备下的效果仍需实际试用。已有文本及图片模型样例联调不代表普遍的改写质量或 OCR 准确率。

## 数据保存与迁移

本地 SQLite 默认数据库为 `backend/.local/resume-agent.sqlite`，按源码位置确定；远程模式使用配置的 PostgreSQL。后端启动时检查并初始化或迁移对应数据库，保留原件、来源与正文快照；遇到不支持的结构或损坏数据库时会报错，不自动删除重建。升级已有数据前，请先停止后端并备份对应数据库。以下命令用于本地 SQLite，不用于备份或迁移 Supabase 正式库。

在 `backend` 目录可手动执行。以下路径对应上面的团队 SQLite 启动示例；若运行时使用其他 SQLite 文件，先核对实际路径再替换：

```powershell
# 首次建立或升级结构；再次执行保留数据
.\.venv\Scripts\python.exe -m app.db init --path .local/team-local.sqlite

# 只读检查，不创建缺失文件或自动修复
.\.venv\Scripts\python.exe -m app.db check --path .local/team-local.sqlite
```

| 数据类别 | 主要内容 |
|---|---|
| 会话与材料 | 消息、附件原件、图页缓存、提取／识别结果 |
| 来源与稿件 | 不可变来源版本、当前及历史正文、确切引用 |
| 建议与决定 | 改写建议、用户答复关联、决定消费与事务结果 |
| Agent 运行 | 运行代次、分析请求、持久事件与上下文记忆 |
| 项目费用 | 调用预留、已结算及未知费用，独立于会话删除保留 |

同会话的引用与写入受范围、版本和有效来源校验；数据库只能保证结构与关联，不能证明用户经历真实或模型表达忠实。工具权限和写稿规则以代码及 [API 说明](backend/API.md) 为准。

## PostgreSQL 与远程部署

现有部署链路为 Vercel 前端 → Render Python 后端 → Supabase PostgreSQL，Supabase Auth 提供身份认证。SQLite 保留为本地兼容方式；一个应用实例使用一种数据库，不自动双写，也不自动把旧 SQLite 数据导入云端。以下配置说明供复现部署使用；复制配置或创建平台项目不代表部署与线上验收已经完成，当前站点核对结果见上方「在线访问与部署状态」。

### 后端配置

在 Render 的私密环境变量编辑器中填写下列配置，不把真实值写进文件、命令行、聊天或 PR：

| 变量 | 用途 |
|---|---|
| `APP_MODE=remote` | 开启服务端认证与远程来源检查；Render 禁止以未认证本地模式启动 |
| `DATABASE_URL` | Supabase 的 PostgreSQL **Session pooler** 连接配置，启用 TLS（`sslmode=require` 或 `verify-full`）；当前连接依赖会话级设置，不使用 Transaction pooler |
| `SUPABASE_URL` | 当前项目的 HTTPS 地址 |
| `SUPABASE_PUBLISHABLE_KEY` | 供后端核对 Supabase Auth 身份的可发布配置；不用高权限服务密钥替代 |
| `PUBLIC_API_URL` | 当前 Render 服务的 HTTPS 根地址，供 Host 检查 |
| `ALLOWED_ORIGINS` | 精确允许的前端 HTTPS 源，多个用逗号分隔，不使用通配符 |
| `ALLOWED_USER_EMAILS` | 受邀账号邮箱，多个用逗号分隔；账号须在 Supabase 中确认邮箱 |
| `AUTH_ACCESS_MODE` | 默认 `invited`，仅允许白名单；明确设为 `open` 时，已验证邮箱账号无需人工审核。两种模式都逐次检查令牌、来源与数据归属 |

后端根目录 `backend`，构建命令 `bash scripts/render_build.sh`，按开关安装主依赖与可选语音依赖／模型；启动命令参考 `render.yaml`，使用一个 worker。Host 的运行任务与恢复逻辑目前不支持横向多实例调度。现有 Render 服务跟踪 `main`，已开启按提交自动部署；仓库 `render.yaml` 的默认值仍为 `autoDeploy: false`，新建服务与现有服务的实际设置需分别核对。推送到 PR 分支不等于已部署生产环境，合并后也必须核对部署加载的准确提交。

首次启动会在专用 `resume_app` schema 建立 PostgreSQL 业务表，并检查结构与迁移历史。SQLite 旧文件仍使用原迁移链；新代码会升级到含会话归属的 schema 16，因此升级原有 SQLite 前须备份，不能把旧版代码直接指向已升级数据库。旧会话归属保持为空，不会分配给第一个登录的人。

初次远程检查保持 `AGENT_ENABLED=0`、`AGENT_BUDGET_CONFIRMED=0`、`VISION_ENABLED=0`。模型、搜索与图片调用另按实际配置启用；启用前必须核对并接续全项目已有费用与预留，不能把新云数据库视为重新获得预算。

### 前端与登录

在 Vercel 设置 `VITE_APP_MODE=remote`、`VITE_API_BASE_URL`、`VITE_SUPABASE_URL`、`VITE_SUPABASE_PUBLISHABLE_KEY` 后重新构建；后端地址使用 HTTPS 根地址。`VITE_` 配置会进入浏览器产物，不能包含数据库密码、模型密钥或 Supabase 高权限凭据。

支持受邀邮箱＋密码及配置开放后的自助注册，后端核对令牌并逐次检查会话归属；附件预览、下载和流式分析同样携带认证。令牌仅在页面内存中保存，刷新或到期后需重新登录，没有自动续期。重新登录前应保留尚未发送的草稿；退出操作会提示未发送文字将被清除。每个新部署环境都需验证实际 Supabase 登录与浏览器联调，测试使用脱敏构造材料；已有站点的基本路径记录不替代新环境验收。

### 邮箱自助注册与找回密码

保留默认受邀模式。开放注册时，后端设 `AUTH_ACCESS_MODE=open`，Vercel 对实际部署环境设 `VITE_AUTH_ACCESS_MODE=open` 并重新构建。前端出现注册入口；Supabase 验证邮箱后，用户即可登录使用，无需人工审核。只改前端变量不会绕过后端白名单。模式切换不迁移或重新认领旧会话；所有用户共享当前数据库的项目预算，不会因为注册新账号增加额度。

上线前在 Supabase 配置：

1. Authentication → Sign In / Providers：启用邮箱密码注册，允许新用户注册，保持 **Confirm email 开启**，不开放匿名登录。
2. URL Configuration：Site URL 使用正式前端 HTTPS 根地址；Redirect URLs 只添加实际使用的正式/预览根地址，不使用宽泛通配符。本应用使用公开 Auth API 的邮件链接回调，链接返回后立即移除 URL fragment，密码重置令牌仅留在内存，不放入存储、不写日志。
3. 配置可向外部用户发信的 **自定义 SMTP**（发信人地址、服务器、端口、用户名及专用密码只在 Supabase 私密填写）。[默认邮件服务](https://supabase.com/docs/guides/auth/auth-smtp)只面向项目团队地址，不能把它当作外部用户注册已可用。保持 Auth 注册/邮件[速率限制](https://supabase.com/docs/guides/auth/rate-limits)，先用两个独立测试邮箱验证收信与隔离。
4. 找回密码入口发送重置邮件；在邮件链接打开的页面设置新密码后，需要重新登录。链接过期或页面刷新丢失内存令牌时，重新申请邮件，不重复提交密码。

UI 成功回执表示请求已提交，不保证邮件已投递；账号已存在时不额外泄露其注册状态。新密码要求8～128字符、两次一致，服务端密码策略仍由 Supabase 最终校验。未完成真实收信、验证链接、改密和跨账号拒绝前，不声称开放注册已验收。

### 调整已有云端累计预算

`AGENT_PROJECT_LIMIT_CENTS` 单位为分，对所有账号共享。新账号、刷新、重新部署均不会重置费用。现有账户会保留较小的上限，**仅修改环境变量不能提高已创建账户的上限**。

经项目预算授权后，先在总账登记增量预留，再把 Render 的 `AGENT_PROJECT_LIMIT_CENTS` 设置为新总上限并部署（期间既有较小账户上限仍生效）。然后在数据库事务中使用应用写锁 `pg_advisory_xact_lock(721493106311)`，核对原上限后仅调整 `resume_app.model_budget_accounts.limit_cents`，不改已用、历史导入或预留；最后读回账户与未结预留。不要删表、重建预算账户或把每个用户都分配一份总额度。更换数据库时先核对原账本及迁移结算，不能把空账户视为获得新预算。

### 本地验证与验收边界

在 `backend` 目录运行原有 SQLite 全量回归：

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -q
```

PostgreSQL 测试需单独准备可销毁的本机数据库，名称以 `resume_test_` 开头，并在仅本轮终端环境设置 `RESUME_TEST_POSTGRES_URL`；不能指向正式库或 Supabase 生产库。测试会清理该专用测试库中的业务数据。然后运行：

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -p 'test_postgres*.py' -v
```

SQLite 全量运行时应不设置 `RESUME_TEST_POSTGRES_URL`，专属 PostgreSQL 测试将明确跳过，数量以当前测试发现结果为准；独立 PostgreSQL 作业实际连接 PostgreSQL，不使用 SQLite 模拟。GitHub Actions 提供独立 PostgreSQL 16 服务进行相同回归，使用的是构造数据与模拟 Auth/模型，不调用真实供应商。

SQLite 与 PostgreSQL 回归覆盖范围不同，跳过项不能计为通过，也不能将两套有重叠的测试数量相加作为独立覆盖量。以当前提交的测试结果为准；离线回归不能证明真实模型质量达标或线上完整任务通过。现有注册登录、保存恢复等基本路径已有记录，完整文件处理／结果读回、直接跨账号资源拒绝、并发与预算接续仍需针对实际环境分别核验。

## 隐私与本地文件

本地方式将会话、附件、稿件和费用记录保存在本机数据库中；远程方式保存到配置的 PostgreSQL 服务。开启模型分析后，所需文字或图片会发送至所配置的模型提供商；可选语音识别在后端所在机器完成，云端是否可用取决于是否安装语音依赖与模型。

回复反馈默认只保存用户确认的问题片段及说明，不自动复制整条回复。浏览器展示遮盖邮箱、手机号及身份证号后的实际提交内容，后端再次遮盖并检查片段归属；姓名、公司等仍需用户自行检查。反馈仅管理员可查看，按提交时间保留 30 天，到期不再展示；配置数据库清理任务后，每分钟删除到期反馈及处理历史。删除会话时可明确勾选同时删除关联反馈。旧版全文记录按原提交时间到期，读取时脱敏，不在更新时擅自改写旧记录。

新环境需由维护者执行 [反馈清理配置](backend/scripts/configure_feedback_retention.sql)，并检查 `cron.job_run_details` 的实际运行结果。该任务使用 Supabase 的 `pg_cron`，与本机后端是否运行无关；数据库停机时无法执行删除，恢复后继续清理。未配置任务时不能宣称已实现自动删除。

`.env`、默认数据库、运行日志、下载的语音模型和其他 `.local/` 内容由 `.gitignore` 排除。忽略规则不能识别任意文件中的密钥或个人信息；请勿将包含个人简历或密钥的文件提交到公开仓库，反馈问题时请先移除个人信息。接口字段与错误说明见 [业务 API 文档](backend/API.md)。
