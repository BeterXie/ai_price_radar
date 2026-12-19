import { COST_CALCULATOR_PATH } from "./cost-calculator";
import { COMPARE_PATH, JSON_TO_COCKPIT_PATH, TOTP_TOOL_PATH } from "./mobile-tabbar";

export const TOOL_SHORTCUTS = [
  { href: TOTP_TOOL_PATH, label: "2FA 验证器", summary: "生成动态验证码" },
  { href: COST_CALCULATOR_PATH, label: "订阅 vs API 计算器", summary: "按用量估算月费" },
  { href: COMPARE_PATH, label: "模型对比", summary: "对比订阅档位和价格" },
  { href: JSON_TO_COCKPIT_PATH, label: "JSON 转 Cockpit", summary: "本地转换 JSON 格式" },
] as const;
