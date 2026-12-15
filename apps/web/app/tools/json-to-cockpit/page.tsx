import type { Metadata } from "next";
import { CockpitJsonConverter } from "@/components/guides/cockpit-json-converter";

export const metadata: Metadata = {
  title: "JSON 转 Cockpit 在线工具",
  description: "在浏览器本地安全地将常见 ChatGPT Session、CPA、Sub2 或 Codex JSON 凭证转换为 Cockpit Tools 可导入格式，全程不上传 Token、不落盘保存。",
  alternates: { canonical: "/tools/json-to-cockpit" },
  openGraph: {
    title: "JSON 转 Cockpit 在线工具 · AI Price Memory / AI Price Radar",
    description: "浏览器本地转换，不上传 token，不写入站内存储。",
    url: "/tools/json-to-cockpit",
  },
};

type SearchParams = Promise<Record<string, string | string[] | undefined>>;

export default async function JsonToCockpitPage({ searchParams }: { searchParams: SearchParams }) {
  const params = await searchParams;
  const rawState = Array.isArray(params.state) ? params.state.at(-1) : params.state;
  return <CockpitJsonConverter previewState={rawState === "error" ? "error" : undefined} />;
}
