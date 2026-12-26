// What the profile page does with a person's API keys.
import { withBasePath } from "@/lib/base-path";

/** Revokes a key once the person confirms it by name: a revoked key cannot be restored, and whatever uses it stops. */
export async function revokeApiKey(
  key: { id: string; name: string },
  confirm: (question: string) => boolean = (question) => window.confirm(question),
): Promise<"revoked" | "kept"> {
  if (!confirm(`Revoke the API key "${key.name}"? Anything that uses it stops working, and this cannot be undone.`)) {
    return "kept";
  }
  const response = await fetch(withBasePath(`/api/profile/keys/${key.id}`), { method: "DELETE" });
  if (!response.ok) throw new Error("Failed to revoke key");
  return "revoked";
}
