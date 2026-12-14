import type { Metadata } from "next";
import { InfoPage } from "@/components/page-shell";
import { AccountClient } from "@/components/account-client";

export const metadata: Metadata = {
  title: "个人中心与推送设置",
  description: "管理 PriceMemo 个人账号、已保存的 2FA 动态验证码、我的店铺与中转站资料，以及邮箱与 QQ 机器人降价提醒设置。",
  alternates: { canonical: "/account" },
  robots: { index: false, follow: true },
};

export default function AccountPage() {
  return (
    <InfoPage className="management-page account-page" title="个人中心">
      <AccountClient />
    </InfoPage>
  );
}
