"use client";

import type { MouseEvent } from "react";
import { ArrowSquareOut } from "@phosphor-icons/react";
import { handleShopOutboundAuxClick, handleShopOutboundClick } from "@/components/shop-risk-modal";

const publicApiBase = process.env.NEXT_PUBLIC_API_BASE_URL || "";

export function ShopVisitButton({
  shopToken,
  sourceUrl,
  shopName,
}: {
  shopToken: string;
  sourceUrl: string;
  shopName?: string;
}) {
  if (sourceUrl.length === 0) return null;

  const recordClick = () => {
    try {
      fetch(`${publicApiBase}/api/v1/shops/${encodeURIComponent(shopToken)}/click`, {
        method: "POST",
        credentials: "include",
        keepalive: true,
      }).catch(() => {});
    } catch {
      // Ignore network error
    }
  };

  const target = {
    url: sourceUrl,
    shopName,
    onConfirmClick: recordClick,
  };

  const handleClick = (event: MouseEvent<HTMLAnchorElement>) => {
    handleShopOutboundClick(event, target);
  };

  const handleAuxClick = (event: MouseEvent<HTMLAnchorElement>) => {
    handleShopOutboundAuxClick(event, target);
  };

  return (
    <a
      href={sourceUrl}
      target="_blank"
      rel="noreferrer nofollow"
      onClick={handleClick}
      onAuxClick={handleAuxClick}
      className="button-primary tactile"
    >
      访问原店铺 <ArrowSquareOut size={17} />
    </a>
  );
}
