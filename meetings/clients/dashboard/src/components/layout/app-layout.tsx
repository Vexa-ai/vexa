"use client";

import { useState } from "react";
import { usePathname } from "next/navigation";
import { Header } from "./header";
import { Sidebar } from "./sidebar";
import { JoinModal } from "@/components/join/join-modal";
import { Toaster } from "@/components/ui/sonner";
import { AuthProvider } from "@/components/auth/auth-provider";
import { RecordingBar } from "@/components/room/recording-bar";
import { NotificationBanner } from "@/components/notifications/notification-banner";

// Routes that don't need the full app layout
const publicRoutes = ["/login", "/auth", "/call/"];

interface AppLayoutProps {
  children: React.ReactNode;
}

export function AppLayout({ children }: AppLayoutProps) {
  const pathname = usePathname();

  // Check if current route is public (shouldn't have sidebar/header)
  const isPublicRoute = publicRoutes.some((route) => pathname.startsWith(route));

  // The recording bar stands outside everything: a page without the app shell, and the wait for the
  // sign-in check, must not hide that this device records.
  return (
    <div className="flex h-screen flex-col">
      <RecordingBar />
      <div className="min-h-0 flex-1 overflow-auto">
        {/* Public routes render without the app shell. */}
        {isPublicRoute ? children : <Shell>{children}</Shell>}
      </div>
    </div>
  );
}

/** For authenticated routes: the sign-in check and the full layout. */
function Shell({ children }: AppLayoutProps) {
  const [sidebarOpen, setSidebarOpen] = useState(false);
  return (
    <AuthProvider>
      <div className="h-full flex flex-col bg-background overflow-hidden">
        <Header onMenuClick={() => setSidebarOpen(true)} />
        <div className="flex flex-1 overflow-hidden">
          <Sidebar isOpen={sidebarOpen} onClose={() => setSidebarOpen(false)} />
          <main className="flex-1 overflow-auto p-4 md:p-6">
            <NotificationBanner />
            {children}
          </main>
        </div>
        <JoinModal />
        <Toaster position="bottom-right" />
      </div>
    </AuthProvider>
  );
}
