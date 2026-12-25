// Tells search engines which pages to leave out, and where this deployment's list of pages is.
import { MetadataRoute } from "next";
import { siteAddress } from "@/lib/site-address";

// Built for each request, so the address is the running deployment's and not the build's.
export const dynamic = "force-dynamic";

export default function robots(): MetadataRoute.Robots {
  const address = siteAddress();
  return {
    rules: [
      {
        userAgent: "*",
        allow: ["/", "/docs"],
        disallow: ["/api/", "/admin/", "/auth/"],
      },
    ],
    ...(address ? { sitemap: `${address}/sitemap.xml` } : {}),
  };
}
