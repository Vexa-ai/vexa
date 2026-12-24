"use client";

import { useCallback, useEffect, useState } from "react";
import { Loader2 } from "lucide-react";
import { AccountList } from "@/components/bot-accounts/account-list";
import { SignInWindow } from "@/components/bot-accounts/sign-in-window";
import {
  AlertDialog,
  AlertDialogAction,
  AlertDialogCancel,
  AlertDialogContent,
  AlertDialogDescription,
  AlertDialogFooter,
  AlertDialogHeader,
  AlertDialogTitle,
} from "@/components/ui/alert-dialog";
import { Button } from "@/components/ui/button";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { useRuntimeConfig } from "@/hooks/use-runtime-config";
import {
  deleteBotAccount,
  listBotAccounts,
  newAccountOwner,
  PLATFORM_NAMES,
  startSignIn,
  type BotAccount,
  type BotAccountList,
  type BotPlatform,
  type Owner,
  type SignInSession,
} from "@/lib/bot-accounts";

function BotAccounts() {
  // undefined while it is read; null when the deployment does not answer for bot accounts.
  const [list, setList] = useState<BotAccountList | null | undefined>(undefined);
  const [platform, setPlatform] = useState<BotPlatform>("google");
  const [chosenOwner, setChosenOwner] = useState<Owner>();
  const [session, setSession] = useState<SignInSession | null>(null);
  const [deleting, setDeleting] = useState<BotAccount | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  const load = useCallback(() => listBotAccounts().then(setList), []);
  useEffect(() => {
    void load();
  }, [load]);

  if (list === undefined) return <Loader2 className="h-5 w-5 animate-spin text-muted-foreground" />;
  if (list === null) {
    return <p className="text-sm text-muted-foreground">Bot accounts are not available on this deployment.</p>;
  }

  const owner = newAccountOwner(list, chosenOwner);
  const run = async (action: () => Promise<void>) => {
    setBusy(true);
    setError("");
    try {
      await action();
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  };
  const signIn = (on: BotPlatform, again?: BotAccount) =>
    run(async () => setSession(await startSignIn(on, owner, again)));

  return (
    <>
      {error && <p role="alert" className="text-sm text-destructive">{error}</p>}
      <div className="flex flex-wrap items-center gap-2">
        <Select value={platform} onValueChange={(value) => setPlatform(value as BotPlatform)}>
          <SelectTrigger aria-label="Bot account platform" className="w-40"><SelectValue /></SelectTrigger>
          <SelectContent>
            {Object.entries(PLATFORM_NAMES).map(([value, name]) => (
              <SelectItem key={value} value={value}>{name}</SelectItem>
            ))}
          </SelectContent>
        </Select>
        {list.managesCompany && (
          <Select value={owner} onValueChange={(value) => setChosenOwner(value as Owner)}>
            <SelectTrigger aria-label="Whose bot account" className="w-40"><SelectValue /></SelectTrigger>
            <SelectContent>
              <SelectItem value="me">Me</SelectItem>
              <SelectItem value="company">Company</SelectItem>
            </SelectContent>
          </Select>
        )}
        <Button disabled={busy} onClick={() => void signIn(platform)}>Sign in a bot account</Button>
      </div>
      <div className="space-y-3">
        <AccountList
          accounts={list.accounts}
          managesCompany={list.managesCompany}
          busy={busy}
          onSignInAgain={(account) => void signIn(account.platform, account)}
          onDelete={setDeleting}
        />
      </div>
      {session && (
        <SignInWindow key={session.id} session={session} onSaved={load} onClose={() => setSession(null)} />
      )}
      <AlertDialog open={deleting !== null} onOpenChange={(open) => !open && setDeleting(null)}>
        <AlertDialogContent>
          <AlertDialogHeader>
            <AlertDialogTitle>Delete {deleting?.display_name}?</AlertDialogTitle>
            <AlertDialogDescription>Its saved sign-in is destroyed; bots stop joining as it.</AlertDialogDescription>
          </AlertDialogHeader>
          <AlertDialogFooter>
            <AlertDialogCancel>Cancel</AlertDialogCancel>
            <AlertDialogAction
              onClick={() => {
                const account = deleting;
                if (account) void run(async () => { await deleteBotAccount(account.id); await load(); });
              }}
            >
              Delete bot account
            </AlertDialogAction>
          </AlertDialogFooter>
        </AlertDialogContent>
      </AlertDialog>
    </>
  );
}

export default function BotAccountsPage() {
  const { config, isLoading } = useRuntimeConfig();
  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-2xl font-semibold tracking-tight">Bot accounts</h1>
        <p className="text-sm text-muted-foreground">
          Signed-in accounts your meeting bots can join as. You sign in yourself, in a browser shown here.
        </p>
      </div>
      {config?.botAccounts ? (
        <BotAccounts />
      ) : (
        !isLoading && (
          <p className="text-sm text-muted-foreground">Bot accounts are not available on this deployment.</p>
        )
      )}
    </div>
  );
}
