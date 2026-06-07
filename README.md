# COC 守秘人助手

基于 LangGraph + DeepSeek + ChromaDB 的 COC（Call of Cthulhu）TRPG AI 守秘人。通过 Web 界面与 AI 守秘人对话，支持规则检索、模组查询、角色卡创建与管理、技能检定等功能。

## 功能

- **规则查询**：基于 COC 第七版规则书 PDF 构建向量库，支持语义 + 关键词混合检索
- **模组查询**：上传模组 PDF 构建专属知识库，按会话隔离
- **角色卡创建**：掷骰 → 选属性 → 选职业 → 分配技能点，完整车卡流程
- **多角色管理**：一个会话支持多个调查员，侧边栏切换
- **技能检定**：自动读取当前角色卡的技能值进行检定，支持奖励/惩罚骰
- **角色卡导出**：导出 `.st` 格式，可直接用于骰子机器人
- **会话管理**：多会话支持，双击重命名，历史消息持久化

## 项目结构

```
cocAgent/
├── app.py                  # Flask 主入口
├── build_knowledge.py      # 构建规则书向量库（仅需运行一次）
├── configs/
│   └── model.yaml          # LLM 参数与系统提示词
├── agent/
│   ├── graph.py            # LangGraph 状态图
│   └── tools/
│       ├── dice_tool.py      # 伤害计算、技能检定
│       ├── character_tool.py # 车卡工具（掷骰、属性、职业、技能）
│       ├── rule_lookup.py    # 规则书 RAG 检索
│       └── module_lookup.py  # 模组 RAG 检索
├── services/
│   ├── llm_service.py      # LLM 工厂
│   ├── rag_service.py      # ChromaDB 向量库 + BM25 混合检索
│   ├── session_store.py    # 会话元数据与角色卡持久化
│   ├── config_service.py   # 配置加载
│   └── log_config.py       # 日志配置
├── templates/
│   └── index.html          # 前端页面
├── static/
│   ├── css/style.css
│   └── js/app.js
├── data/                   # 运行时数据（自动创建）
│   ├── checkpoints.db      # 对话历史
│   ├── sessions_meta.json  # 会话名称
│   └── characters/         # 角色卡存储
├── knowledge/              # PDF 文件存放
└── chroma_db/              # 向量库持久化目录
```

## 快速开始

### 1. 环境准备

Python 3.10+，安装依赖：

```bash
pip install flask langchain langgraph langchain-chroma chromadb
pip install langchain-huggingface sentence-transformers
pip install pypdf jieba rank-bm25 openai python-dotenv
```

### 2. 配置

复制 `.env.example` 为 `.env`，填入你的 API Key：

```env
LLM_TYPE=chat.completions
LLM_MODEL=deepseek-v4-pro
LLM_BASE_URL=https://api.deepseek.com
LLM_API_KEY=sk-your-key-here
HF_ENDPOINT=https://hf-mirror.com
```

系统提示词在 `configs/model.yaml` 中可自定义。

### 3. 构建规则书向量库

将规则书 PDF 放入 `knowledge/` 目录，运行：

```bash
python build_knowledge.py 你的规则书.pdf
```

模组 PDF 也可通过命令行构建，或在 Web 界面侧边栏上传。

### 4. 启动

```bash
python app.py
```

访问 `http://localhost:5000`。

## 使用指南

### 车卡

在对话框中告诉守秘人：

> "帮我创建一张角色卡"

Agent 会依次调用工具完成掷骰、确认属性、选择职业、分配技能点。要创建多张角色卡时说"再创建一张"。

### 技能检定

> "我要用侦查检定"
> "手枪检定，有一个奖励骰"

Agent 自动从当前活跃角色卡读取技能值并掷骰。

### 模组上传

侧边栏"知识库"区域上传模组 PDF，每个会话的模组相互隔离。上传后可通过对话查询：

> "这个模组里有什么线索？"
> "NPC 有哪些？"

### 导出角色卡

侧边栏角色卡区域点击 📋 按钮，`.st` 格式自动复制到剪贴板，可直接粘贴到骰子机器人。


## 技术栈

| 组件 | 技术 |
|------|------|
| Web 框架 | Flask |
| LLM | DeepSeek (OpenAI 兼容 API) |
| Agent | LangGraph StateGraph + SqliteSaver |
| 向量库 | ChromaDB |
| 嵌入模型 | BAAI/bge-small-zh-v1.5 |
| 混合检索 | 向量相似度 + BM25 → RRF 融合 |
