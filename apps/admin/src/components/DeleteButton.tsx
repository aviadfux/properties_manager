// Deletes a record made by mistake, after the person confirms. The API refuses a record still in use;
// the message says by what (ActionError), and nothing changes.
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { ActionError } from "./form";

const danger =
  "inline-flex items-center gap-2 rounded-full border border-red-200 bg-white px-4 py-2 text-sm font-semibold text-red-700 hover:bg-red-50 disabled:opacity-50";
const dangerSmall = "text-xs font-semibold text-red-700 hover:underline disabled:opacity-50";

export function DeleteButton({
  label,
  busyLabel,
  confirm,
  onDelete,
  onDone,
  small = false,
}: {
  label: string;
  busyLabel: string;
  confirm: string;
  onDelete: () => Promise<void>;
  onDone?: () => void;
  small?: boolean;
}) {
  const queries = useQueryClient();
  const remove = useMutation({
    mutationFn: onDelete,
    onSuccess: async () => {
      onDone?.();
      // Lists, counts and the to-do list all change: read everything again.
      await queries.invalidateQueries();
    },
  });
  return (
    <div>
      <button
        type="button"
        className={small ? dangerSmall : danger}
        disabled={remove.isPending}
        onClick={() => window.confirm(confirm) && remove.mutate()}
      >
        {remove.isPending ? busyLabel : label}
      </button>
      <ActionError error={remove.error} />
    </div>
  );
}
