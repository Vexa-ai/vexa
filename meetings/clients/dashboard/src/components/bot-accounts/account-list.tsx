// The list of bot accounts, with buttons for who may change them.
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent } from "@/components/ui/card";
import { canManage, isCompany, PLATFORM_NAMES, type BotAccount } from "@/lib/bot-accounts";

interface AccountListProps {
  accounts: BotAccount[];
  managesCompany: boolean;
  busy: boolean;
  onSignInAgain: (account: BotAccount) => void;
  onDelete: (account: BotAccount) => void;
}

/** One row per account; only who may change an account sees its buttons. */
export function AccountList({ accounts, managesCompany, busy, onSignInAgain, onDelete }: AccountListProps) {
  if (accounts.length === 0) {
    return (
      <Card>
        <CardContent className="py-10 text-center text-sm text-muted-foreground">No bot accounts yet.</CardContent>
      </Card>
    );
  }
  return accounts.map((account) => (
    <Card key={account.id}>
      <CardContent className="flex flex-wrap items-center gap-3 py-4">
        <div className="min-w-0 flex-1">
          <p className="truncate font-medium">{account.display_name}</p>
          <p className="text-sm text-muted-foreground">
            {PLATFORM_NAMES[account.platform] ?? account.platform} · {isCompany(account) ? "Company" : "Me"}
          </p>
        </div>
        <Badge variant={account.state === "ok" ? "secondary" : "destructive"}>
          {account.state === "ok" ? "OK" : "Signed out"}
        </Badge>
        {canManage(account, managesCompany) && (
          <>
            {account.state === "signed_out" && (
              <Button disabled={busy} onClick={() => onSignInAgain(account)}>Sign in again</Button>
            )}
            <Button
              variant="outline"
              className="text-destructive"
              aria-label={`Delete ${account.display_name}`}
              disabled={busy}
              onClick={() => onDelete(account)}
            >
              Delete
            </Button>
          </>
        )}
      </CardContent>
    </Card>
  ));
}
