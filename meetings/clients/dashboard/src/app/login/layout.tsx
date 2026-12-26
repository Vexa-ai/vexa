// The frame of the sign-in page: the page and its short messages.
"use client";

import { Toaster } from "@/components/ui/sonner";

export default function LoginLayout({
  children,
}: {
  children: React.ReactNode;
}) {
  return (
    <>
      {children}
      <Toaster position="bottom-right" />
    </>
  );
}
