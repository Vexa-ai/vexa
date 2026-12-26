// The front page: sends a person to the meeting the link names, else to the list.
import { redirect } from "next/navigation";
import { homeTarget } from "@/lib/home-target";

export default async function HomePage({
  searchParams,
}: {
  searchParams: Promise<Record<string, string | string[] | undefined>>;
}) {
  redirect(homeTarget((await searchParams).meeting));
}
