import { useState } from "react";

import { Button } from "../../components/ui";
import { useI18n } from "../../i18n/useI18n";

import { SaveAsMemoryModal } from "./SaveAsMemoryModal";

export function SaveMemoryAction({
  content,
  busy,
  datasetId,
  conversationId,
}: {
  content: string;
  busy: boolean;
  datasetId?: string | null;
  conversationId?: string;
}) {
  const { t } = useI18n();
  const [open, setOpen] = useState(false);
  if (!content.trim()) return null;
  return (
    <>
      <Button
        variant="link"
        size="sm"
        disabled={busy}
        onClick={() => {
          setOpen(true);
        }}
      >
        {t("memoryCaptureTitle")}
      </Button>
      {open && (
        <SaveAsMemoryModal
          content={content}
          datasetId={datasetId}
          conversationId={conversationId}
          onClose={() => {
            setOpen(false);
          }}
        />
      )}
    </>
  );
}
