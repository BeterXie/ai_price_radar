import type { Metadata } from "next";
import { InfoPage } from "@/components/page-shell";
import { TotpVault } from "@/components/totp-vault";

export const metadata: Metadata = {
  title: "在线 2FA 验证器（谷歌身份验证器网页版）",
  description: "免费在线 2FA 动态验证码工具（谷歌身份验证器网页版），支持自定义账号名称、单条与批量密钥导入、浏览器本地缓存以及登录后的云端加密同步。",
  alternates: { canonical: "/tools/2fa" },
};

export default function TwoFactorToolPage() {
  return (
    <InfoPage
      eyebrow="指南与工具"
      title="在线 2FA 验证器"
      description="谷歌身份验证器网页版。输入 2FA 密钥实时生成 6 位动态验证码，支持设置名称、本地缓存及登录后云端同步。"
    >
      <TotpVault mode="page" />
    </InfoPage>
  );
}
