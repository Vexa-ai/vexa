// The list of pages for search engines: the sign-in page, the one page a visitor can open.
import { MetadataRoute } from "next";
import { siteAddress } from "@/lib/site-address";

// Built for each request, so the address is the running deployment's and not the build's.
export const dynamic = "force-dynamic";

export default function sitemap(): MetadataRoute.Sitemap {
  const address = siteAddress();
  if (!address) return [];
  return [{ url: `${address}/login`, changeFrequency: "monthly", priority: 1.0 }];
}
