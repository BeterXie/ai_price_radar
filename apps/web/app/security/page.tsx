import type { Metadata } from "next";
import { FactLedger, InfoPage } from "@/components/page-shell";

export const metadata: Metadata = {
  title: "安全说明",
  description: "了解 AI Price Memory 项目的安全漏洞报告范围、私密披露渠道、测试边界以及公开商家数据源采集的 SSRF 与安全隔离防护策略。",
  alternates: { canonical: "/security" },
};

const items = [
  ["报告范围", "欢迎报告认证绕过、敏感信息泄露、服务端请求伪造、注入、跨站脚本、权限控制和依赖供应链问题。请不要访问他人数据、破坏服务或执行大规模扫描。"],
  ["提交方式", "请使用仓库所有者 GitHub 资料页关联的邮箱私下报告，附上受影响版本、复现步骤、影响范围和建议修复。不要在公开 Issue 中发布可直接利用的细节。"],
  ["数据源边界", "商家 Feed 只接受 HTTPS 公网地址，并拒绝本地、私网和保留 IP；导入器限制响应体积并按统一数据模型校验。"],
 ] as const;

export default function SecurityPage() {
  return <InfoPage eyebrow="项目安全" title="安全与负责任披露" description="请通过私密渠道提交可复现的安全问题，并尽量减少测试影响。"><FactLedger items={items} /></InfoPage>;
}
