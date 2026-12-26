// The choice of whose a new bot account will be.
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { newAccountOwner, type BotAccountList, type Owner } from "@/lib/bot-accounts";

interface OwnerChoiceProps {
  list: BotAccountList;
  chosen?: Owner;
  onChoose: (owner: Owner) => void;
}

/** Whose a new account will be; only who manages the company's accounts has a choice. */
export function OwnerChoice({ list, chosen, onChoose }: OwnerChoiceProps) {
  if (!list.managesCompany) return null;
  return (
    <Select value={newAccountOwner(list, chosen)} onValueChange={(value) => onChoose(value as Owner)}>
      <SelectTrigger aria-label="Whose bot account" className="w-40"><SelectValue /></SelectTrigger>
      <SelectContent>
        <SelectItem value="me">Me</SelectItem>
        <SelectItem value="company">Company</SelectItem>
      </SelectContent>
    </Select>
  );
}
