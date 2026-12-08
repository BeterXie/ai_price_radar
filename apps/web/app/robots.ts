import type { MetadataRoute } from "next";
import { SITE_URL } from "@/lib/site";

export default function robots(): MetadataRoute.Robots {
  return {
    rules: {
      userAgent: "*",
      allow: "/",
      disallow: [
        "/admin",
        "/api/v1/admin/",
        "/*?*in_stock=",
        "/*?*auto_delivery=",
        "/*?*warranty=",
        "/*?*delivery_type=",
        "/*?*period=",
        "/*?*comparable=",
        "/*?*sort=",
        "/*?*exclude=",
        "/*?*min_price=",
        "/*?*max_price=",
        "/*?*updated_within_hours=",
        "/*?*q=",
        "/*?*source_platform=",
        "/*?*page=",
      ],
    },
    sitemap: `${SITE_URL}/sitemap.xml`,
    host: SITE_URL,
  };
}
