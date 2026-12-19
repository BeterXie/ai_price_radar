import type { BrandName } from "./catalog";
import { TOOLS_PATH } from "./mobile-tabbar";

export const TOOL_CATEGORIES = ["对话助手", "编程开发", "图像设计", "影音创作", "写作办公", "搜索研究", "智能体"] as const;
export type ToolCategory = (typeof TOOL_CATEGORIES)[number];
export const TOOL_FILTERS = ["可查报价", "我的收藏", ...TOOL_CATEGORIES] as const;
export type ToolFilter = "全部" | (typeof TOOL_FILTERS)[number];
export type ToolScope = ToolFilter | "Skills 技能库";

export function normalizeToolScope(value: ToolScope | "skills" | "tools"): ToolScope {
  if (value === "skills") return "Skills 技能库";
  if (value === "tools") return "全部";
  return value;
}

export type AiTool = {
  id: string;
  name: string;
  category: ToolCategory;
  summary: string;
  url: string;
  keywords: string;
  brand?: BrandName;
};

// Only set brand when the tool has a corresponding PriceMemo quote directory.
const inventory = [
  { id: "chatgpt", name: "ChatGPT", category: "对话助手", summary: "写作、问答与数据分析", url: "https://chatgpt.com/", keywords: "OpenAI GPT 聊天 图片 画图 编程 代码 Plus Pro", brand: "OpenAI" },
  { id: "gemini", name: "Gemini", category: "对话助手", summary: "多模态问答与图片生成", url: "https://gemini.google.com/", keywords: "Google 谷歌 聊天 画图 生图 AI Pro Ultra", brand: "Gemini" },
  { id: "claude", name: "Claude", category: "对话助手", summary: "长文分析与代码协作", url: "https://claude.com/", keywords: "Anthropic 写作 编程 写代码 聊天 Claude Code Pro Max", brand: "Claude" },
  { id: "grok", name: "Grok", category: "对话助手", summary: "实时搜索与话题问答", url: "https://grok.com/", keywords: "xAI 推特 聊天 热点", brand: "Grok" },
  { id: "deepseek", name: "DeepSeek", category: "对话助手", summary: "拆解推理题、分析代码逻辑", url: "https://chat.deepseek.com/", keywords: "深度求索 数学 编程 聊天" },
  { id: "doubao", name: "豆包", category: "对话助手", summary: "语音对话、写文案与生成图片", url: "https://www.doubao.com/", keywords: "Doubao 字节跳动 聊天 写作 生图 画图" },
  { id: "kimi", name: "Kimi", category: "对话助手", summary: "阅读长文档，提炼资料要点", url: "https://www.kimi.com/", keywords: "月之暗面 Moonshot PDF 总结 聊天" },
  { id: "qwen", name: "千问", category: "对话助手", summary: "中英文问答、写作与编程", url: "https://chat.qwen.ai/", keywords: "通义千问 Qwen 阿里巴巴 聊天 写代码" },

  { id: "cursor", name: "Cursor", category: "编程开发", summary: "在编辑器里读写代码", url: "https://cursor.com/", keywords: "IDE 补全 重构 编程助手 Pro", brand: "Cursor" },
  { id: "copilot", name: "GitHub Copilot", category: "编程开发", summary: "补全代码，辅助审查改动", url: "https://github.com/features/copilot", keywords: "微软 Microsoft VS Code 写代码 Code Review" },
  { id: "v0", name: "v0", category: "编程开发", summary: "用自然语言生成网页原型", url: "https://v0.app/", keywords: "Vercel 前端 网站 UI React 写代码" },
  { id: "replit", name: "Replit", category: "编程开发", summary: "在线编写、运行和发布应用", url: "https://replit.com/", keywords: "IDE 写代码 网站 部署" },

  { id: "jimeng", name: "即梦 AI", category: "图像设计", summary: "用提示词或参考图创作图像", url: "https://jimeng.jianying.com/", keywords: "Jimeng 字节跳动 生图 画图 绘画 图片 视频" },
  { id: "recraft", name: "Recraft", category: "图像设计", summary: "生成矢量图标与品牌插画", url: "https://www.recraft.ai/", keywords: "SVG Logo 生图 画图 绘画 图片" },
  { id: "ideogram", name: "Ideogram", category: "图像设计", summary: "制作带文字的海报和配图", url: "https://ideogram.ai/", keywords: "排版 生图 画图 绘画 图片" },
  { id: "figma", name: "Figma AI", category: "图像设计", summary: "设计界面，快速搭建交互原型", url: "https://www.figma.com/ai/", keywords: "UI UX 网页 设计稿" },

  { id: "kling", name: "可灵 AI", category: "影音创作", summary: "将文字或静态图片变成视频", url: "https://klingai.com/", keywords: "快手 Kling 视频生成 图生视频 动画" },
  { id: "runway", name: "Runway", category: "影音创作", summary: "生成视频片段与视觉特效", url: "https://runway.com/", keywords: "RunwayML 视频生成 剪辑 动画" },
  { id: "suno", name: "Suno", category: "影音创作", summary: "根据歌词和曲风创作歌曲", url: "https://suno.com/", keywords: "音乐 作曲 唱歌 音频" },
  { id: "elevenlabs", name: "ElevenLabs", category: "影音创作", summary: "把文字转成多语言旁白", url: "https://elevenlabs.io/", keywords: "TTS 语音 配音 音频 朗读" },

  { id: "notion", name: "Notion AI", category: "写作办公", summary: "整理会议记录和团队知识库", url: "https://www.notion.com/product/ai", keywords: "笔记 文档 总结 会议纪要" },
  { id: "aippt", name: "AiPPT", category: "写作办公", summary: "从主题或大纲生成演示文稿", url: "https://www.aippt.cn/", keywords: "PPT 幻灯片 汇报 演讲 课件" },
  { id: "deepl", name: "DeepL", category: "写作办公", summary: "翻译多语言文本和文档", url: "https://www.deepl.com/translator", keywords: "中英互译 PDF 译文" },
  { id: "grammarly", name: "Grammarly", category: "写作办公", summary: "校对英文语法，调整行文语气", url: "https://www.grammarly.com/", keywords: "润色 拼写 英语 邮件" },

  { id: "perplexity", name: "Perplexity", category: "搜索研究", summary: "搜索网页，沿引用核对原文", url: "https://www.perplexity.ai/", keywords: "检索 资料 联网 问答" },
  { id: "metaso", name: "秘塔 AI 搜索", category: "搜索研究", summary: "检索中文资料，梳理相关线索", url: "https://metaso.cn/", keywords: "Metaso 秘塔搜索 学术 联网" },
  { id: "notebooklm", name: "Gemini Notebook", category: "搜索研究", summary: "围绕上传的资料提问和归纳", url: "https://notebook.google/", keywords: "NotebookLM Google 谷歌 笔记 文献 PDF 播客" },
  { id: "scholar", name: "Semantic Scholar", category: "搜索研究", summary: "查找学术论文与引用关系", url: "https://www.semanticscholar.org/", keywords: "学术搜索 文献 科研" },

  { id: "muse", name: "MUSE", category: "智能体", summary: "个人任务与日程助理", url: "https://muse.ai/join", keywords: "Meta 邀请码 Agent 助手", brand: "MUSE" },
  { id: "manus", name: "Manus", category: "智能体", summary: "分步完成调研和报告整理", url: "https://manus.im/", keywords: "Agent 自动化 研究" },
  { id: "dify", name: "Dify", category: "智能体", summary: "搭建知识库问答和 AI 工作流", url: "https://dify.ai/", keywords: "Agent 自动化 RAG 应用开发" },
  { id: "n8n", name: "n8n", category: "智能体", summary: "连接不同应用，自动执行任务", url: "https://n8n.io/", keywords: "Agent 自动化 工作流 API" },
] as const satisfies readonly AiTool[];

export type ToolId = (typeof inventory)[number]["id"];
export const AI_TOOLS: readonly (AiTool & { id: ToolId })[] = inventory;
export const toolPath = (id: string) => TOOLS_PATH + "/" + id;
export function toolScopeFromFilter(value: string | undefined): ToolFilter {
  return TOOL_FILTERS.find(filter => filter === value) || "全部";
}

export function toolDirectoryHref(scope: ToolScope, searchTerm = "", currentSearch = "") {
  const current = new URLSearchParams(currentSearch);
  const params = new URLSearchParams();
  if (scope === "Skills 技能库") {
    params.set("category", "skills");
    for (const key of ["tag", "model"] as const) {
      const value = current.getAll(key).at(-1)?.slice(0, 50);
      if (value) params.set(key, value);
    }
    // Mirror ContentIndex.single() while dropping the stale pagination offset
    // after the search term changes.
    if (current.getAll("view").at(-1) === "card") params.set("view", "card");
  } else if (scope !== "全部") {
    params.set("filter", scope);
  }
  const query = searchTerm.trim().slice(0, 100);
  if (query) params.set("q", query);
  return params.size ? TOOLS_PATH + "?" + params : TOOLS_PATH;
}

export function matchesTool(tool: AiTool, query: string) {
  const text = [tool.name, tool.category, tool.summary, tool.keywords, tool.url]
    .join(" ").toLowerCase().replace(/\s/g, "");
  return query.toLowerCase().trim().split(/\s+/).every(word => text.includes(word));
}
