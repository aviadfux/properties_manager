// What a file's scanned pages mean for the review: read by text recognition (check with extra care), or not
// read at all (type those details). Nothing for Word, text and typed PDF files.
import type { FileText } from "@/data/documents";
import { useI18n } from "@/i18n";

export function ScanNotice({ file }: { file: FileText }) {
  const { t } = useI18n();
  if (!file.recognizedPages && !file.unreadPages) return null;
  return (
    <div role="note" className="mt-3 space-y-1 rounded-lg bg-amber-50 px-4 py-2 text-sm text-amber-900">
      {file.recognizedPages > 0 && <p>{t.agreements.recognized(file.recognizedPages)}</p>}
      {file.unreadPages > 0 && <p>{t.agreements.unread(file.unreadPages)}</p>}
    </div>
  );
}
